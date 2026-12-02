import { ChangeDetectionStrategy, Component, computed, inject, input, OnDestroy, OnInit, ViewChild, } from '@angular/core';
import { editor as MonacoEditor } from '@codingame/monaco-vscode-editor-api';
import { Store } from '@ngrx/store';
import { Subject } from 'rxjs';
import { CollapsibleElementComponent } from '../../shared/collapsible-element.component';
import { DetailsSelectors } from '../ngrx/details.selectors';
import { MethodEditorBehaviours } from './method-editor-behaviours';
import { MonacoEditorComponent } from './monaco-editor.component';
import { MethodEditorActions } from './ngrx/method-editor.actions';
import { MethodEditorSelectors } from './ngrx/method-editor.selectors';
import { LoadMethodDialogComponent } from './load-method-dialog.component';

@Component({
  selector: 'app-method-editor',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [CollapsibleElementComponent, MonacoEditorComponent, LoadMethodDialogComponent],
  template: `
    <app-collapsible-element [name]="'Method Editor'" [heightResizable]="true" (contentHeightChanged)="onContentHeightChanged()"
                             [initialContentHeight]="400" (collapseStateChanged)="collapsed = $event" [codiconName]="'codicon-list-flat'">

      @if (!collapsed) {
        <div class="h-full flex flex-col" content>
          @if (versionMismatch()) {
            <div class="w-full bg-yellow-100 px-2 py-1.5 text-xs text-end border-b border-stone-100">
              {{ method().last_author }} has updated the method. You cannot save without refreshing first.
              <button class="bg-white rounded-sm border-stone-300 border px-2 py-1 ml-2" (click)="forceRefreshMethod()">
                Discard my changes and refresh
              </button>
            </div>
          }
          <div class="flex border-b-4 bg-slate-100 border-slate-200">
            <span class=" px-2 py-0.5">Tags:</span>
            <input class="w-full bg-white rounded outline-none px-2 py-0.5" type="text" [value]="tags()" #methodTags
                   (input)="onTagsChanged(methodTags.value)">
          </div>
          <app-monaco-editor class="block rounded-xs flex-1 pl-1" [editorSizeChange]="editorSizeChange"
                             [unitId]="unitId()" (editorIsReady)="onEditorReady($event)"
                             [dropFileEnabled]="isStopped()" [dropFileDisabledReason]="dropFileDisabledReason"
                             [editorOptions]="editorOptions()" [fileUriPrefix]="'method_editor'"/>
        </div>
      }
      @if (!collapsed) {
        <div floating class="flex flex-row items-center gap-2">
          @if (methodEditorIsDirty()) {
            <button (click)="onSaveButtonClicked()" [disabled]="versionMismatch()"
                    class="bg-green-200 flex items-center text-black px-3 py-1.5 rounded-md border border-slate-200"
                    [class.!bg-gray-200]="versionMismatch()">
              <span class="codicon codicon-save text-lg!"></span>
              <span class="ml-2">Save</span>
            </button>
          }
          @if (methodEditorIsDirty() && isProcessUnit()) {
            <button (click)="onRefreshButtonClicked()" [disabled]="versionMismatch()"
                    class="bg-slate-100 flex items-center text-black px-3 py-1.5 rounded-md border border-slate-200"
                    [class.!bg-gray-200]="versionMismatch()"
                    title="Refresh: discard unsaved changes and reload the saved method">
              <span class="codicon codicon-discard text-lg!"></span>
            </button>
          }
          @if (isProcessUnit()) {
            <button (click)="onLoadButtonClicked()" [disabled]="versionMismatch()"
                    class="bg-slate-100 flex items-center text-black px-3 py-1.5 rounded-md border border-slate-200"
                    [class.!bg-gray-200]="versionMismatch()">
              <span class="codicon codicon-git-stash-pop text-lg!"></span>
              <span class="ml-2">Load</span>
            </button>
          }
        </div>
      }
      <app-load-method-dialog content #loadDialog></app-load-method-dialog>
    </app-collapsible-element>
  `,
})

export class MethodEditorComponent implements OnInit, OnDestroy {
  unitId = input<string>();
  recentRunId = input<string>();
  @ViewChild(LoadMethodDialogComponent) private loadDialog?: LoadMethodDialogComponent;
  private store = inject(Store);
  protected isProcessUnit = computed(() => this.store.selectSignal(DetailsSelectors.processUnitId)() !== undefined);
  protected isStopped = computed(() => !this.controlState().is_running);
  protected editorSizeChange = new Subject<void>();
  protected collapsed = false;
  protected editorOptions = computed(() => {
    return {readOnly: this.recentRunId() !== undefined, readOnlyMessage: {value: 'You cannot edit an already executed program'}};
  });
  protected methodEditorIsDirty = this.store.selectSignal(MethodEditorSelectors.isDirty);
  protected versionMismatch = this.store.selectSignal(MethodEditorSelectors.versionMismatch);
  protected method = this.store.selectSignal(MethodEditorSelectors.method);
  protected controlState = this.store.selectSignal(DetailsSelectors.controlState);
  protected tags = this.store.selectSignal(MethodEditorSelectors.tags);
  private componentDestroyed = new Subject<void>();

  get dropFileDisabledReason() {
    if(this.recentRunId() !== undefined) return 'Cannot replace an already run program';
    if(!this.isStopped()) return 'Cannot replace a running program';
    return '';
  }

  ngOnInit() {
    const unitId = this.unitId();
    const recentRunId = this.recentRunId();
    if(unitId !== undefined) {
      this.store.dispatch(MethodEditorActions.methodEditorComponentInitializedForUnit({unitId}));
    } else if(recentRunId !== undefined) {
      this.store.dispatch(MethodEditorActions.methodEditorComponentInitializedForRecentRun({recentRunId}));
    }
  }

  onEditorReady(editor: MonacoEditor.IStandaloneCodeEditor) {
    new MethodEditorBehaviours(this.store, this.componentDestroyed, editor);
  }

  ngOnDestroy() {
    this.componentDestroyed.next();
    this.store.dispatch(MethodEditorActions.methodEditorComponentDestroyed());
  }

  onSaveButtonClicked() {
    this.store.dispatch(MethodEditorActions.saveButtonClicked());
  }

  onContentHeightChanged() {
    this.editorSizeChange.next();
  }

  onRefreshButtonClicked() {
    const unitId = this.unitId();
    if(unitId === undefined) return;
    this.store.dispatch(MethodEditorActions.methodRefreshRequested({unitId}));
  }

  forceRefreshMethod() {
    const unitId = this.unitId();
    if(unitId === undefined) return;
    this.store.dispatch(MethodEditorActions.methodRefreshRequested({unitId}));
  }

  onTagsChanged(tags: string) {
    this.store.dispatch(MethodEditorActions.tagsChanged({tags}));
  }

  onLoadButtonClicked() {
    this.loadDialog?.open();
  }
}
