import { inject, Injectable } from '@angular/core';
import { Actions, createEffect, ofType } from '@ngrx/effects';
import { concatLatestFrom } from '@ngrx/operators';
import { Store } from '@ngrx/store';
import { map, mergeMap, of, switchMap, takeUntil } from 'rxjs';
import { PersistedMethodService, ProcessUnitService, RecentRunsService } from '../../../api';
import { PubSubService } from '../../../shared/pub-sub.service';
import { DetailsSelectors } from '../../ngrx/details.selectors';
import { MethodEditorActions } from './method-editor.actions';
import { MethodEditorSelectors } from './method-editor.selectors';

// noinspection JSUnusedGlobalSymbols
@Injectable()
export class MethodEditorEffects {
  private actions = inject(Actions);
  private store = inject(Store);
  private processUnitService = inject(ProcessUnitService);
  private persistedMethodService = inject(PersistedMethodService);
  private recentRunsService = inject(RecentRunsService);
  private pubSubService = inject(PubSubService);

  saveMethodEditorModel = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.saveButtonClicked, MethodEditorActions.saveKeyboardShortcutPressed),
    concatLatestFrom(() => [
      this.store.select(DetailsSelectors.processUnit),
      this.store.select(MethodEditorSelectors.method),
    ]),
    switchMap(([_, unit, method]) => {
      if(unit === undefined) return of();
      return this.processUnitService.saveMethod({unitId: unit.id, requestBody: method}).pipe(
        map(response => MethodEditorActions.modelSaved({newVersion: response.version})));
    }),
  ));

  deletePersistedMethod = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.deletePersistedMethodClicked),
    switchMap(({id}) => {
      return this.persistedMethodService.deletePersistedMethod({persistedMethodId: id});
    })
  ), {dispatch: false});

  // savePersistedMethod = createEffect(() => this.actions.pipe(
  //   ofType(MethodEditorActions.saveButtonClicked, MethodEditorActions.saveKeyboardShortcutPressed),
  //   concatLatestFrom(() => [
  //     this.store.select(DetailsSelectors.processUnit),
  //     this.store.select(MethodEditorSelectors.method),
  //     this.store.select(MethodEditorSelectors.tags)
  //   ]),
  //   switchMap(([_, unit, method, tags]) => {
  //     if(unit === undefined) return of();
  //     const persistedMethod: PersistedMethod = {
  //       method_content: method.lines.map(line => line.content).join('\n'),
  //       process_unit_name: unit.name,
  //       save_timestamp: formatISO(new Date()),
  //       tags: tags,
  //     };
  //     return this.persistedMethodService.savePersistedMethod({requestBody: persistedMethod, unitId: unit.id});
  //   }),
  // ), {dispatch: false});

  fetchContentWhenComponentInitializedForUnit = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodEditorComponentInitializedForUnit),
    switchMap(({unitId}) => {
      if(unitId === undefined) return of();
      return this.processUnitService.getMethodAndState({unitId}).pipe(
        map(methodAndState => MethodEditorActions.methodFetchedInitially({methodAndState})));
    }),
  ));

  fetchContentWhenComponentInitializedForRecentRun = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodEditorComponentInitializedForRecentRun),
    switchMap(({recentRunId}) => {
      if(recentRunId === undefined) return of();
      return this.recentRunsService.getRecentRunMethodAndState({runId: recentRunId}).pipe(
        map(methodAndState => MethodEditorActions.methodFetchedInitially({methodAndState})));
    }),
  ));

  subscribeForMethodUpdatesFromBackend = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodEditorComponentInitializedForUnit),
    mergeMap(({unitId}) => {
      return this.pubSubService.subscribeMethod(unitId).pipe(
        takeUntil(this.actions.pipe(ofType(MethodEditorActions.methodEditorComponentDestroyed))),
        map(_ => MethodEditorActions.methodUpdatedOnBackend({unitId})),
      );
    }),
  ));

  subscribeForMethodStateUpdatesFromBackend = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodEditorComponentInitializedForUnit),
    mergeMap(({unitId}) => {
      return this.pubSubService.subscribeMethodState(unitId).pipe(
        takeUntil(this.actions.pipe(ofType(MethodEditorActions.methodEditorComponentDestroyed))),
        map(_ => MethodEditorActions.methodStateUpdatedOnBackend({unitId})),
      );
    }),
  ));

  fetchMethodOnUpdateFromBackend = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodUpdatedOnBackend),
    mergeMap(({unitId}) => {
      return this.processUnitService.getMethod({unitId}).pipe(
        map(method => MethodEditorActions.methodFetchedDueToUpdate({method})),
      );
    }),
  ));

  fetchMethodStateOnUpdateFromBackend = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodStateUpdatedOnBackend),
    mergeMap(({unitId}) => {
      return this.processUnitService.getMethodAndState({unitId}).pipe(
        map(methodAndState => MethodEditorActions.methodStateFetchedDueToUpdate({methodAndState})),
      );
    }),
  ));

  fetchMethodRefreshRequest = createEffect(() => this.actions.pipe(
    ofType(MethodEditorActions.methodRefreshRequested),
    mergeMap(({unitId}) => {
      return this.processUnitService.getMethod({unitId}).pipe(
        map(method => MethodEditorActions.methodFetchedDueToUpdate({method})),
      );
    }),
  ));
}
