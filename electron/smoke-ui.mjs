/** Check an already-running packaged Electron app started with --remote-debugging-port=9222. */
import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';

const endpoint = process.env.PCOS_SMOKE_CDP ?? 'http://127.0.0.1:9222';
const seededPlanId = process.env.PCOS_SMOKE_PLAN_ID ?? 'e37060d4-b57f-5b20-bc9f-d05a3510ac2b';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

async function waitFor(condition, label, timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try { if (await condition()) return; } catch { /* UI may still be loading */ }
    await pause(500);
  }
  throw new Error(`Timed out waiting for ${label}`);
}

let page;
await waitFor(async () => {
  const pages = await (await fetch(`${endpoint}/json/list`)).json();
  page = pages.find(item => item.type === 'page' && item.url.startsWith('pcos://app/'));
  return !!page;
}, 'packaged app page');

const socket = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((resolve, reject) => {
  socket.addEventListener('open', resolve, { once: true });
  socket.addEventListener('error', reject, { once: true });
});

let nextId = 0;
function command(method, params = {}) {
  const id = ++nextId;
  return new Promise((resolve, reject) => {
    const onMessage = event => {
      const message = JSON.parse(event.data);
      if (message.id !== id) return;
      socket.removeEventListener('message', onMessage);
      if (message.error || message.result?.exceptionDetails) reject(new Error(JSON.stringify(message)));
      else resolve(message.result);
    };
    socket.addEventListener('message', onMessage);
    socket.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await command('Runtime.evaluate', { expression, returnByValue: true });
  return result?.result?.value;
}

async function assertSharedPageWheelScroll(route, componentSelector, nestedSelector = null) {
  await evaluate(`location.hash = ${JSON.stringify(route)}`);
  await waitFor(async () => await evaluate(`!!document.querySelector(${JSON.stringify(componentSelector)})`),
    `route ${route}`);
  if (nestedSelector) {
    await waitFor(async () => await evaluate(`!!document.querySelector(${JSON.stringify(nestedSelector)})`),
      `nested view ${nestedSelector}`);
  }

  const probeId = 'pcos-smoke-scroll-probe';
  await evaluate(`(() => {
    document.getElementById(${JSON.stringify(probeId)})?.remove();
    const probe = document.createElement('div');
    probe.id = ${JSON.stringify(probeId)};
    probe.setAttribute('aria-hidden', 'true');
    probe.style.cssText = 'display:block;height:1400px;min-height:1400px;pointer-events:none';
    document.querySelector('.main-content').append(probe);
    document.querySelector('.main-content').scrollTop = 0;
    return true;
  })()`);
  const point = await evaluate(`(() => {
    const rect = document.querySelector('.main-content').getBoundingClientRect();
    return { x: Math.round(rect.left + Math.min(220, rect.width / 2)),
             y: Math.round(rect.top + Math.min(220, rect.height / 2)) };
  })()`);
  try {
    await command('Input.dispatchMouseEvent', {
      type: 'mouseWheel', x: point.x, y: point.y, deltaX: 0, deltaY: 500,
    });
    await waitFor(async () => await evaluate('document.querySelector(".main-content")?.scrollTop > 0'),
      `shared page wheel scroll on ${route}`, 5000);
    const scrollTop = await evaluate('document.querySelector(".main-content").scrollTop');
    assert.ok(scrollTop > 0, `Mouse wheel did not move the shared page on ${route}`);
  } finally {
    await evaluate(`(() => {
      document.getElementById(${JSON.stringify(probeId)})?.remove();
      const page = document.querySelector('.main-content');
      if (page) page.scrollTop = 0;
    })()`);
  }
}

try {
  const scrollRoutes = [
    ['#/pipelines', 'app-pipelines'],
    ['#/captures', 'app-captures'],
    ['#/agents', 'app-agents'],
    ['#/agent-builder', 'app-agent-builder'],
    ['#/workflows?view=plans', 'app-workflows', 'app-automations'],
    ['#/workflows?view=bots', 'app-workflows', 'app-bots'],
    ['#/workflows?view=history', 'app-workflows', 'app-agents'],
    ['#/monitoring', 'app-monitoring'],
    ['#/settings', 'app-settings'],
    ['#/desktop-access', 'app-desktop-access'],
  ];
  for (const [route, component, nested] of scrollRoutes) {
    await assertSharedPageWheelScroll(route, component, nested);
  }
  console.log(`Packaged page scrolling passed on ${scrollRoutes.length} routed views.`);

  if (!await evaluate('location.hash.startsWith("#/pipelines")')) {
    await evaluate('location.hash = "#/pipelines"');
  }
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('Open YouTube in Firefox'), 'pipeline');
  assert.equal(await evaluate('document.body.innerText.includes("Sample demo")'), true);
  await evaluate(`Array.from(document.querySelectorAll('.list-item'))
    .find(item => item.textContent.includes('Open YouTube in Firefox')).click()`);
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('TASK GRAPH'), 'pipeline detail');
  // The current pipeline detail view opens the automation plan; Agent Builder
  // is a first-class route and no longer depends on a removed inline button.
  await evaluate('location.hash = "#/agent-builder"');
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('Agents & task bots'), 'agent builder');
  await waitFor(async () => await evaluate('!!document.querySelector("input[name=expectedResultText]")'), 'visible result criterion');
  assert.equal(await evaluate('document.body.innerText.includes("complete line that appears only when the task succeeds")'), true);
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('Agent permissions are managed per agent.'), 'agent safety panel');
  assert.equal(await evaluate('document.body.innerText.includes("Prepare typed workflow")'), true);
  if (process.env.PCOS_SMOKE_LM_STUDIO) {
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Add local model profile')).click()`);
    const setInput = async (selector, value) => evaluate(`(() => {
      const input = document.querySelector(${JSON.stringify(selector)});
      if (!input) return false;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`);
    const modelId = process.env.PCOS_SMOKE_LM_STUDIO_MODEL ?? 'lfm2.5-1.2b-instruct';
    assert.equal(await setInput('input[name="profileName"]', 'Packaged LM Studio smoke'), true);
    assert.equal(await setInput('input[name="profileModel"]', modelId), true);
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Save profile')).click()`);
    await waitFor(async () => await evaluate(`Array.from(document.querySelectorAll('select[name="profile"] option'))
      .some(option => option.textContent.includes(${JSON.stringify(modelId)}))`), 'live LM Studio profile saved');
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Test connection & discover models')).click()`);
    await waitFor(async () => (await evaluate('document.body.innerText')).includes('model maximum'),
      'LM Studio model context metadata');
    const connectionText = await evaluate('document.body.innerText');
    assert.ok(connectionText.includes(`Configured model ${modelId} is loaded and available.`),
      'Agent Builder did not show the configured model as loaded');
    assert.ok(connectionText.includes('active context 8192'),
      'Agent Builder did not show the active context length');
    assert.ok(connectionText.includes('model maximum 128000'),
      'Agent Builder did not show the model maximum context length');
    console.log(`Live LM Studio model state and context displayed for ${modelId}.`);
  }
  if (process.env.PCOS_SMOKE_TYPED_PIPELINE_ID) {
    const rawTypedPipelineId = process.env.PCOS_SMOKE_TYPED_PIPELINE_ID;
    const typedPipelineId = encodeURIComponent(rawTypedPipelineId);
    await evaluate(`location.hash = ${JSON.stringify(`#/agent-builder?pipeline=${typedPipelineId}`)}`);
    await waitFor(async () => (await evaluate('document.body.innerText')).includes('Prepare typed workflow'), 'typed workflow builder');
    await waitFor(async () => await evaluate('document.querySelector("select[name=pipeline]")?.value') === rawTypedPipelineId, 'requested typed pipeline selection');
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Prepare typed workflow')).click()`);
    await waitFor(async () => (await evaluate('document.body.innerText')).includes('desktop_action'), 'typed desktop action preview');
    const publishState = await evaluate(`(() => {
      const button = Array.from(document.querySelectorAll('button'))
        .find(item => item.textContent.includes('publish typed workflow'));
      return {
        found: !!button,
        disabled: button?.disabled ?? true,
        warning: document.querySelector('.workflow-warning')?.textContent?.trim() ?? '',
      };
    })()`);
    assert.equal(publishState.found, true, 'Typed workflow publish button is missing');
    assert.equal(publishState.disabled, false, `Typed workflow cannot publish: ${publishState.warning || 'button is disabled'}`);
    const unboundCreateDisabled = await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Create permissioned agent'))?.disabled ?? true`);
    assert.equal(unboundCreateDisabled, true, 'Agent creation must wait for its published workflow and model profile');
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('publish typed workflow')).click()`);
    await waitFor(async () => (await evaluate('document.body.innerText')).includes('Request exact desktop approval'), 'published typed workflow');

    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Add local model profile')).click()`);
    const setInput = async (selector, value) => evaluate(`(() => {
      const input = document.querySelector(${JSON.stringify(selector)});
      if (!input) return false;
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)});
      input.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    })()`);
    assert.equal(await setInput('input[name="profileName"]', 'Packaged smoke profile'), true);
    assert.equal(await setInput('input[name="profileModel"]', 'smoke-model'), true);
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Save profile')).click()`);
    await waitFor(async () => await evaluate(`Array.from(document.querySelectorAll('button'))
      .some(button => button.textContent.includes('Create permissioned agent') && !button.disabled)`), 'bound agent creation enabled');
    const expectedAgentName = await evaluate('document.querySelector("input[name=agentName]")?.value ?? ""');
    assert.ok(expectedAgentName, 'The selected pipeline did not populate an agent name');
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Create permissioned agent')).click()`);
    const createdAgentMessage = `Created ${expectedAgentName}`;
    await waitFor(async () => (await evaluate('document.body.innerText')).includes(createdAgentMessage), 'saved pipeline-bound agent');
    await evaluate(`Array.from(document.querySelectorAll('button'))
      .find(button => button.textContent.includes('Request exact desktop approval')).click()`);
    await waitFor(async () => (await evaluate('location.hash')).startsWith('#/desktop-access'), 'approval review navigation');
  }

  await evaluate('location.hash = "#/desktop-access"');
  await waitFor(async () => await evaluate('document.querySelector("h1")?.innerText === "Desktop Access"'), 'desktop access');
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('Authority: available'), 'desktop authority');
  assert.equal(await evaluate('document.body.innerText.includes("Could not load requests")'), false);
  assert.equal(await evaluate('document.body.innerText.includes("Request pointer-center test")'), true);

  await evaluate('location.hash = "#/captures"');
  await waitFor(async () => await evaluate('document.querySelector("h2")?.innerText === "Capture Sessions"'), 'captures');
  await waitFor(async () => {
    return await evaluate('!!document.querySelector("button.btn-record") && !!document.querySelector("input.task-input")');
  }, 'OpenAdapt recording controls');

  await evaluate(`location.hash = ${JSON.stringify(`#/workflows?view=plans&plan=${encodeURIComponent(seededPlanId)}`)}`);
  await waitFor(async () => await evaluate('document.querySelector("h2")?.innerText === "Automation Planner"'), 'automation planner');
  await waitFor(async () => await evaluate('document.querySelectorAll(".list-item").length > 0'), 'saved plan');
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('Simulate plan'), 'plan detail');
  assert.equal(await evaluate('document.body.innerText.includes("Synthetic sample · no AI generation")'), true);
  await waitFor(async () => (await evaluate('document.body.innerText')).toLowerCase().includes('live execution readiness'), 'permission review panel');
  assert.equal(await evaluate('document.body.innerText.includes("simulation is the only run mode")'), true);
  if (process.env.PCOS_SMOKE_EXPECT_HISTORY === '1') {
    await waitFor(async () => (await evaluate('document.body.innerText')).toLowerCase().includes('saved simulation history'), 'history after restart');
  }
  if (process.env.PCOS_SMOKE_DISCONNECT === '1') {
    await command('Network.enable');
    await command('Network.setBlockedURLs', { urls: ['*automation_runs/*/events'] });
  }
  await evaluate('Array.from(document.querySelectorAll("button")).find(b => b.textContent.includes("Simulate plan")).click()');
  if (process.env.PCOS_SMOKE_DISCONNECT === '1') {
    await waitFor(async () => (await evaluate('document.body.innerText')).includes('Live event view disconnected'), 'disconnected event state');
    await waitFor(async () => await evaluate('document.querySelectorAll(".simulation-history button").length > 0'), 'saved history after disconnect');
    await evaluate('document.querySelector(".simulation-history button").click()');
  }
  await waitFor(async () => (await evaluate('document.body.innerText')).includes('verification not performed'), 'persisted simulated result');
  const body = await evaluate('document.body.innerText');
  assert.match(body, /Saved simulation history/i);
  assert.match(body, /simulated/i);
  assert.match(body, /Would run; no action executed/i);
  if (process.env.PCOS_SMOKE_SCREENSHOT) {
    const screenshot = await command('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    await writeFile(process.env.PCOS_SMOKE_SCREENSHOT, Buffer.from(screenshot.data, 'base64'));
  }
  console.log('Electron UI smoke passed: pipeline → agent builder → desktop access → capture continuation → saved simulation replay.');
} finally {
  socket.close();
}
