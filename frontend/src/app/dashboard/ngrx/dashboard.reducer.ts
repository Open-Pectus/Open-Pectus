import { createReducer, on } from '@ngrx/store';
import { produce } from 'immer';
import { RecentRun } from '../../api';
import { DashboardActions } from './dashboard.actions';

export interface DashboardState {
  recentRunsFilter: string;
  loadAllRecentRuns: boolean;
  hasLoadedAllRecentRuns: boolean;
  recentRuns: RecentRun[];
}

const initialState: DashboardState = {
  recentRunsFilter: '',
  loadAllRecentRuns: false,
  hasLoadedAllRecentRuns: false,
  recentRuns: [],
};

const reducer = createReducer(initialState,
  on(DashboardActions.recentRunsFilterChanged, (state, {filter}) => produce(state, draft => {
    draft.recentRunsFilter = filter;
    draft.loadAllRecentRuns = true;
  })),
  on(DashboardActions.recentRunsLoaded, (state, {recentRuns}) => produce(state, draft => {
    draft.recentRuns = recentRuns;
    draft.hasLoadedAllRecentRuns = state.loadAllRecentRuns;
  })),
  on(DashboardActions.loadAllRecentRunsClicked, state => produce(state, draft => {
    draft.loadAllRecentRuns = true;
  })),
);

export const dashboardSlice = {name: 'dashboard', reducer};
