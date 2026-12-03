import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { Store } from '@ngrx/store';
import { DashboardActions } from './ngrx/dashboard.actions';
import { DashboardProcessUnitsComponent } from './process-units/dashboard-process-units.component';
import { RecentRunsComponent } from './recent-runs/recent-runs.component';
import { DashboardSelectors } from './ngrx/dashboard.selectors';

@Component({
  selector: 'app-dashboard',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [DashboardProcessUnitsComponent, RecentRunsComponent],
  template: `
    <div class="flex justify-center">
      <div class="flex flex-col max-w-5xl mx-4 lg:mx-8 mb-8">
        <div class="text-xl font-semibold my-6 text-gray-500">Process Units:</div>
        <app-dashboard-process-units class="mb-6"/>
        <div class="flex justify-between items-center">
          <div class="text-xl font-semibold my-6 text-gray-500">Recent Runs:</div>
          <input type="text" placeholder="Filter Recent Runs" size="25" class="border-b-2 border-slate-400 p-1" #filterInput
                 (input)="filterChange(filterInput.value)">
        </div>
        <app-recent-runs class="mb-8"/>
        @if (!loadAllRecentRuns()) {
          <button class="px-4 py-3 bg-slate-700 text-white self-center rounded" (click)="onLoadAllClicked()">Load all recent runs</button>
        } @else if (!hasLoadedAllRecentRuns()) {
          <div class="h-12"><!--padding so things don't jump while we load all recent runs--></div>
        }
      </div>
    </div>
  `
})
export class DashboardComponent {
  private store = inject(Store);
  protected loadAllRecentRuns = this.store.selectSignal(DashboardSelectors.loadAllRecentRuns);
  protected hasLoadedAllRecentRuns = this.store.selectSignal(DashboardSelectors.hasLoadedAllRecentRuns);

  filterChange(filter: string) {
    this.store.dispatch(DashboardActions.recentRunsFilterChanged({filter}));
  }

  protected onLoadAllClicked() {
    this.store.dispatch(DashboardActions.loadAllRecentRunsClicked());
  }
}
