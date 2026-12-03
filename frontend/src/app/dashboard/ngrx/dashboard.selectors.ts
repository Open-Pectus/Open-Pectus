import { createFeatureSelector, createSelector } from '@ngrx/store';
import { dashboardSlice, DashboardState } from './dashboard.reducer';

export class DashboardSelectors {
  static selectFeature = createFeatureSelector<DashboardState>(dashboardSlice.name);
  static recentRunsFilter = createSelector(this.selectFeature, state => state.recentRunsFilter);
  static loadAllRecentRuns = createSelector(this.selectFeature, state => state.loadAllRecentRuns);
  static hasLoadedAllRecentRuns = createSelector(this.selectFeature, state => state.hasLoadedAllRecentRuns);
  static recentRuns = createSelector(this.selectFeature, state => state.recentRuns);
}
