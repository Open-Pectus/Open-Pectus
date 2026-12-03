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
            class="m-auto max-w-7xl rounded-lg border border-slate-500 drop-shadow-2xl  drop-shadow-gray-500 max-h-4/5 overscroll-contain">
      <div class="p-3 bg-slate-600 text-white flex justify-between items-center">
        <h1 class="font-bold">Persisted Methods</h1>
        <button class="codicon codicon-close text-[21px]!" (click)="close()"></button>
      </div>

      <div class="grid grid-cols-[5fr_2fr] grid-rows-1 gap-3 h-180 p-3">
        <div class="flex flex-col gap-1">
          <input type="text" placeholder="Filter Methods" class="p-1 w-full outline-none rounded border border-slate-300" #filterInput
                 (input)="filter.set(filterInput.value)">
          <app-table class="overflow-y-scroll scrollbar-track-stone-100 scrollbar-thumb-gray-300 block"
                     [columns]="columns" [data]="persistedMethods()" [filter]="filter()"
                     [extractId]="method => method.id" [dateFormat]="'yyyy-MM-dd HH:mm:ss'"
                     [selectedRow]="chosenMethod()" [defaultSort]="defaultSort"
                     (rowClicked)="onRowClicked($event)" [lightHeader]="true"></app-table>
        </div>
        <div class="flex flex-col gap-3 overflow-hidden">
          <h2 class="font-semibold">Method Preview</h2>
          <div class="border border-slate-400 rounded overflow-auto whitespace-pre grow px-1">{{ chosenMethod()?.method_content }}</div>
          <div class="flex justify-between">
            <button [disabled]="chosenMethod() === undefined"
                    class="bg-green-200 disabled:bg-slate-100 rounded py-1.5 px-3 flex items-center gap-2 border border-slate-200"
                    (click)="onLoadClicked(chosenMethod())">
              <span class="codicon codicon-git-stash-pop text-sm!"></span>
              Load
            </button>
            <button [disabled]="chosenMethod() === undefined"
                    class="bg-red-200 disabled:bg-slate-100 rounded py-1.5 px-3 flex items-center gap-2 border border-slate-200"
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
