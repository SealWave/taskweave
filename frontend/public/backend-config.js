(() => {
  const port = new URLSearchParams(window.location.search).get('backend_port');
  const validPort = port && /^\d{1,5}$/.test(port) && Number(port) >= 1024 && Number(port) <= 65535;
  window.__PCOS_BACKEND_URL__ = validPort
    ? `http://127.0.0.1:${Number(port)}/api`
    : (localStorage.getItem('pcos_backend_url') || 'http://127.0.0.1:8000/api');
})();
