import { CommonModule } from '@angular/common';
import { Component, signal } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import { AutomationsComponent } from '../automations/automations';
import { BotsComponent } from '../bots/bots';
import { AgentsComponent } from '../agents/agents';

@Component({
  selector: 'app-workflows',
  standalone: true,
  imports: [CommonModule, AutomationsComponent, BotsComponent, AgentsComponent],
  templateUrl: './workflows.html',
  styleUrls: ['./workflows.css'],
})
export class WorkflowsComponent {
  view = signal<'plans' | 'bots' | 'history'>('plans');

  constructor(private route: ActivatedRoute, private router: Router) {
    const view = this.route.snapshot.queryParamMap.get('view');
    if (view === 'bots' || view === 'history') this.view.set(view);
    this.route.queryParams.subscribe(params => {
      if (params['view'] === 'bots' || params['view'] === 'history') this.view.set(params['view']);
      else this.view.set('plans');
    });
  }

  selectView(view: 'plans' | 'bots' | 'history'): void {
    this.view.set(view);
    this.router.navigate([], { relativeTo: this.route, queryParams: { ...this.route.snapshot.queryParams, view }, replaceUrl: true });
  }
}

@Component({
  standalone: true,
  template: '',
})
export class LegacyWorkflowRedirectComponent {
  constructor(route: ActivatedRoute, router: Router) {
    const view = route.snapshot.routeConfig?.path === 'bots' ? 'bots' : 'plans';
    router.navigate(['/workflows'], { queryParams: { ...route.snapshot.queryParams, view }, replaceUrl: true });
  }
}
