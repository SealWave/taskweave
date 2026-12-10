import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    loadComponent: () => import('./layout/layout').then(m => m.AppLayoutComponent),
    children: [
      { path: '', redirectTo: 'pipelines', pathMatch: 'full' },
      {
        path: 'agents',
        loadComponent: () => import('./agents/agents').then(m => m.AgentsComponent)
      },
      {
        path: 'agent-builder',
        loadComponent: () => import('./agent-builder/agent-builder').then(m => m.AgentBuilderComponent)
      },
      {
        path: 'captures',
        loadComponent: () => import('./captures/captures').then(m => m.CapturesComponent)
      },
      {
        path: 'pipelines',
        loadComponent: () => import('./pipelines/pipelines').then(m => m.PipelinesComponent)
      },
      { path: 'workflows', loadComponent: () => import('./workflows/workflows').then(m => m.WorkflowsComponent) },
      { path: 'bots', loadComponent: () => import('./workflows/workflows').then(m => m.LegacyWorkflowRedirectComponent) },
      { path: 'automations', loadComponent: () => import('./workflows/workflows').then(m => m.LegacyWorkflowRedirectComponent) },
      {
        path: 'monitoring',
        loadComponent: () => import('./monitoring/monitoring').then(m => m.MonitoringComponent)
      },
      {
        path: 'settings',
        loadComponent: () => import('./settings/settings').then(m => m.SettingsComponent)
      },
      { path: 'desktop-access', loadComponent: () => import('./desktop-access/desktop-access').then(m => m.DesktopAccessComponent) },
      { path: '**', redirectTo: 'pipelines' }
    ]
  }
];
