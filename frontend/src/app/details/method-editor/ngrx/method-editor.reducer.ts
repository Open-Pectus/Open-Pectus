import { createReducer, on } from '@ngrx/store';
import { produce } from 'immer';
import { Method, MethodState } from '../../../api';
import { UtilMethods } from '../../../shared/util-methods';
import { MethodEditorActions } from './method-editor.actions';

export interface MethodEditorState {
  isDirty: boolean;
  versionMismatch: boolean;
  method: Method;
  methodState: MethodState;
}

const initialState: MethodEditorState = {
  isDirty: false,
  versionMismatch: false,
  method: {lines: [], tags: '', version: 0, last_author: ''},
  methodState: {
    started_line_ids: [],
    executed_line_ids: [],
    injected_line_ids: [],
    content_locked_line_ids: [],
    locked_line_ids: [],
  },
};

const reducer = createReducer(initialState,
  on(MethodEditorActions.methodEditorComponentDestroyed, () => {
    return {...initialState};
  }),
  on(MethodEditorActions.methodFetchedInitially, (state, {methodAndState}) => produce(state, draft => {
    draft.isDirty = false;
    draft.method = methodAndState.method;
    draft.methodState = methodAndState.state;
  })),
  on(MethodEditorActions.methodFetchedDueToUpdate, (state, {method}) => produce(state, draft => {
    if(state.isDirty) {
      draft.versionMismatch = true;
    } else {
      draft.method = method;
    }
  })),
  on(MethodEditorActions.methodFetchedDueToRefresh, (state, {method}) => produce(state, draft => {
    draft.method = method;
    draft.isDirty = false;
    draft.versionMismatch = false;
  })),
  on(MethodEditorActions.methodStateFetchedDueToUpdate, (state, {methodAndState}) => produce(state, draft => {
    if(!UtilMethods.arrayEquals(draft.methodState.executed_line_ids, methodAndState.state.executed_line_ids)) {
      draft.methodState.executed_line_ids = methodAndState.state.executed_line_ids;
    }
    if(!UtilMethods.arrayEquals(draft.methodState.injected_line_ids, methodAndState.state.injected_line_ids)) {
      draft.methodState.injected_line_ids = methodAndState.state.injected_line_ids;
    }
    if(!UtilMethods.arrayEquals(draft.methodState.started_line_ids, methodAndState.state.started_line_ids)) {
      draft.methodState.started_line_ids = methodAndState.state.started_line_ids;
    }
    if(!UtilMethods.arrayEquals(draft.methodState.locked_line_ids, methodAndState.state.locked_line_ids,)) {
      draft.methodState.locked_line_ids = methodAndState.state.locked_line_ids;
    }
    if(!UtilMethods.arrayEquals(draft.methodState.content_locked_line_ids, methodAndState.state.content_locked_line_ids,)) {
      draft.methodState.content_locked_line_ids = methodAndState.state.content_locked_line_ids;
    }

    const idsToSync = [
      ...methodAndState.state.executed_line_ids,
      ...methodAndState.state.started_line_ids,
      ...methodAndState.state.locked_line_ids,
      ...methodAndState.state.content_locked_line_ids,
    ];
    idsToSync.forEach((lockedLineId) => {
      const oldLine = draft.method.lines.find(line => line.id === lockedLineId);
      const newLineIndex = methodAndState.method.lines.findIndex(line => line.id === lockedLineId);
      const newLine = methodAndState.method.lines[newLineIndex];
      if(newLine === undefined) {
        console.warn('Backend designated a non-existing line id as executed! This is fine if you\'re using MSW.');
        return;
      }
      if(oldLine === undefined) {
        draft.method.lines.splice(newLineIndex, 0, newLine);
      } else {
        oldLine.content = newLine.content;
      }
    });
  })),
  on(MethodEditorActions.modelSaved, (state, {newVersion}) => produce(state, draft => {
    draft.isDirty = false;
    draft.method.version = newVersion;
  })),
  on(MethodEditorActions.tagsSaved, state => produce(state, draft => {
    draft.isDirty = false;
  })),
  on(MethodEditorActions.linesChanged, (state, {lines}) => produce(state, draft => {
    draft.isDirty = true;
    draft.method.lines = lines;
  })),
  on(MethodEditorActions.tagsChanged, (state, {tags}) => produce(state, draft => {
    draft.method.tags = tags;
    draft.isDirty = true;
  })),
  on(MethodEditorActions.loadPersistedMethodClicked, (state, {content, tags}) => produce(state, draft => {
    draft.method.lines = content.split('\n').map(lineContent => ({id: crypto.randomUUID(), content: lineContent}));
    draft.method.tags = tags;
    draft.isDirty = true;
  })),
);

export const methodEditorSlice = {name: 'methodEditor', reducer};
