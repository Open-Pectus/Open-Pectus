import { Component, ElementRef, inject, signal, ViewChild } from '@angular/core';
import { DefaultTableSort, TableColumn, TableComponent, TableSortDirection } from '../../shared/table.component';
import { PersistedMethod, PersistedMethodService } from '../../api';
import { MethodEditorActions } from './ngrx/method-editor.actions';
import { Store } from '@ngrx/store';

@Component({
  imports: [
    TableComponent
  ],
  selector: 'app-load-method-dialog',
  template: `
    <dialog #dialog closedby="any"
            class="m-auto max-w-7xl rounded-lg p-3 border border-slate-400 drop-shadow-2xl  drop-shadow-gray-500 max-h-4/5 overscroll-contain">
      <div class="grid grid-cols-[5fr_2fr] grid-rows-1 gap-2 max-h-175">
        <div class="flex flex-col">
          <input type="text" placeholder="Filter Methods" class="p-1 w-full border-none outline-none" #filterInput
                 (input)="filter.set(filterInput.value)">
          <app-table class="overflow-y-auto block" [columns]="columns" [data]="persistedMethods()" [filter]="filter()"
                     [extractId]="method => method.id" [dateFormat]="'yyyy-MM-dd HH:mm:ss'"
                     [defaultSort]="defaultSort" (rowClicked)="onRowClicked($event)"></app-table>
        </div>
        <div class="flex flex-col gap-2 overflow-hidden">
          <h2 class="font-semibold">Method Preview</h2>
          <div class="border border-slate-500 rounded overflow-auto whitespace-pre grow px-1">
            {{ chosenMethod()?.method_content }}
          </div>
          <div class="flex justify-between gap-3">
            <button [disabled]="chosenMethod() === undefined"
                    class="bg-green-300 disabled:bg-gray-200 rounded py-1 px-4 flex items-center gap-2"
                    (click)="onLoadClicked(chosenMethod())">
              <span class="codicon codicon-git-stash-pop text-sm!"></span>
              Load
            </button>
            <button [disabled]="chosenMethod() === undefined"
                    class="bg-red-200 disabled:bg-gray-200 rounded py-1 px-4 flex items-center gap-2"
                    (click)="onDeleteClicked(chosenMethod())">
              <span class="codicon codicon-trash text-sm!"></span>
              Delete
            </button>
          </div>
        </div>
      </div>
    </dialog>
  `,
})
export class LoadMethodDialogComponent {
  store = inject(Store);
  persistedMethodsService = inject(PersistedMethodService);
  @ViewChild('dialog') private dialog?: ElementRef<HTMLDialogElement>;
  protected persistedMethods = signal<PersistedMethod[]>([]);
  protected filter = signal<string | undefined>(undefined);
  protected chosenMethod = signal<PersistedMethod | undefined>(undefined);
  protected readonly defaultSort: DefaultTableSort<PersistedMethod> = {columnKey: 'save_timestamp', direction: TableSortDirection.Descending};
  protected readonly columns = [
    {
      header: 'Process Unit Name',
      key: 'process_unit_name',
    },
    {
      header: 'Tags',
      key: 'tags',
    },
    {
      header: 'Save Date',
      key: 'save_timestamp',
      isDate: true,
    },
  ] satisfies TableColumn<PersistedMethod>[];

  open() {
    this.dialog?.nativeElement.showModal();
    this.persistedMethodsService.getPersistedMethods().subscribe(value => this.persistedMethods.set(value));
  }

  close() {
    this.dialog?.nativeElement.close();
  }

  onRowClicked(persistedMethod: PersistedMethod) {
    this.chosenMethod.set(persistedMethod);
  }

  onLoadClicked(persistedMethod?: PersistedMethod) {
    if(persistedMethod === undefined) return;
    this.store.dispatch(MethodEditorActions.loadPersistedMethodClicked({content: persistedMethod.method_content, tags: persistedMethod.tags}));
    this.close();
  }

  onDeleteClicked(persistedMethod?: PersistedMethod) {
    if(persistedMethod === undefined) return;
    this.chosenMethod.set(undefined);
    this.persistedMethods.update(persistedMethods => persistedMethods.filter(toFilter => toFilter.id !== persistedMethod.id));
    this.store.dispatch(MethodEditorActions.deletePersistedMethodClicked({id: persistedMethod.id}));
  }
}
