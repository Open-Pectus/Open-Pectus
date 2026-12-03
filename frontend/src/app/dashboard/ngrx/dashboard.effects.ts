import { inject, Injectable } from '@angular/core';
import { Actions, createEffect, ofType } from '@ngrx/effects';
import { map, of, switchMap } from 'rxjs';
import { RecentRunsService } from '../../api';
import { DashboardActions } from './dashboard.actions';
import { concatLatestFrom } from '@ngrx/operators';
import { DashboardSelectors } from './dashboard.selectors';
import { Store } from '@ngrx/store';

@Injectable()
export class DashboardEffects {
  private actions = inject(Actions);
  private recentRunsService = inject(RecentRunsService);
  private store = inject(Store);

  loadRecentRunsOnComponentInitialization = createEffect(() => this.actions.pipe(
    ofType(DashboardActions.recentRunsInitialized, DashboardActions.recentRunsFilterChanged, DashboardActions.loadAllRecentRunsClicked),
    concatLatestFrom(() => [
      this.store.select(DashboardSelectors.loadAllRecentRuns),
      this.store.select(DashboardSelectors.hasLoadedAllRecentRuns),
    ]),
    switchMap(([_, loadAll, hasLoadedAllRecentRuns]) => {
      if(hasLoadedAllRecentRuns) return of();
      return this.recentRunsService.getRecentRuns({limit: loadAll ? undefined : 10}).pipe(
        map(recentRuns => DashboardActions.recentRunsLoaded({recentRuns})));
    }),
  ));
}
