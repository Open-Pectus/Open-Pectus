import { Component, effect, ElementRef, inject, input, viewChild } from '@angular/core';
import { UnitControlCommands } from '../unit-control-commands.';
import { DetailsActions } from '../ngrx/details.actions';
import { Store } from '@ngrx/store';
import { MethodEditorActions } from '../method-editor/ngrx/method-editor.actions';
import { DetailsSelectors } from '../ngrx/details.selectors';
import { MethodEditorSelectors } from '../method-editor/ngrx/method-editor.selectors';

@Component({
  imports: [],
  selector: 'app-start-dirty-dialog',
  template: `
    <dialog closedby="any" #startDirtyDialog [style.position-area]="'center span-right'" [style.position-anchor]="anchorName()"
            class="rounded-lg border border-slate-500 drop-shadow-2xl  drop-shadow-gray-500 px-4 py-3 max-h-svh">
      <h1 class="mb-2">You have unsaved changes how do you want to proceed?</h1>
      <div class="flex gap-2 justify-between">
        <button (click)="saveAndStart()" class="bg-green-300 px-3 py-1.5 rounded border border-slate-300">Save & Start</button>
        <button (click)="revertAndStart()" class="bg-yellow-200 px-3 py-1.5 rounded border border-slate-300">Revert changes & Start</button>
        <button (click)="cancelStart()" class="bg-red-300 px-3 py-1.5 rounded border border-slate-300">Cancel</button>
      </div>
    </dialog>
  `,
})
export class StartDirtyDialogComponent {
  private store = inject(Store);
  anchorName = input.required<string>();
  private startDirtyDialog = viewChild<ElementRef<HTMLDialogElement>>('startDirtyDialog');
  private readonly unitId = this.store.selectSignal(DetailsSelectors.processUnitId);
  private readonly methodIsDirty = this.store.selectSignal(MethodEditorSelectors.isDirty);
  private commandAwaitingProcess?: UnitControlCommands;

  open() {
    this.startDirtyDialog()?.nativeElement.showModal();
  }

  private processCommandOnceMethodClean = effect(() => {
    if(this.methodIsDirty() || this.commandAwaitingProcess === undefined) return;
    this.store.dispatch(DetailsActions.processUnitCommandButtonClicked({command: this.commandAwaitingProcess}));
    this.startDirtyDialog()?.nativeElement.close();
  });

  protected saveAndStart() {
    this.store.dispatch(MethodEditorActions.saveButtonClicked());
    this.commandAwaitingProcess = UnitControlCommands.Start;
  }

  protected revertAndStart() {
    const unitId = this.unitId();
    if(unitId === undefined) return;
    this.store.dispatch(MethodEditorActions.methodRefreshRequested({unitId}));
    this.commandAwaitingProcess = UnitControlCommands.Start;
  }

  protected cancelStart() {
    this.startDirtyDialog()?.nativeElement.close();
  }
}
