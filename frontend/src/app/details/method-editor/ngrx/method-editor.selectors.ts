import { createFeatureSelector, createSelector } from '@ngrx/store';
import { methodEditorSlice, MethodEditorState } from './method-editor.reducer';

export class MethodEditorSelectors {
  static selectFeature = createFeatureSelector<MethodEditorState>(methodEditorSlice.name);
  static isDirty = createSelector(this.selectFeature, state => state.isDirty);
  static method = createSelector(this.selectFeature, state => state.method);
  static methodState = createSelector(this.selectFeature, state => state.methodState);
  static methodLines = createSelector(this.method, method => method.lines);
  static methodContent = createSelector(this.methodLines, methodLines => methodLines.map(line => line.content).join('\n'));
  static methodTags = createSelector(this.method, method => method.tags);
  static tags = createSelector(this.selectFeature, state => state.method.tags);
  static lineIds = createSelector(this.methodLines, methodLines => methodLines.map(line => line.id));
  static injectedLineIds = createSelector(this.methodState, methodState => methodState.injected_line_ids);
  static executedLineIds = createSelector(this.methodState, methodState => methodState.executed_line_ids);
  static startedLineIds = createSelector(this.methodState, methodState => methodState.started_line_ids);
  static lockedLineIds = createSelector(this.methodState, methodState => methodState.locked_line_ids);
  static contentLockedLineIds = createSelector(this.methodState, methodState => methodState.content_locked_line_ids);
  static versionMismatch = createSelector(this.selectFeature, state => state.versionMismatch);
}
