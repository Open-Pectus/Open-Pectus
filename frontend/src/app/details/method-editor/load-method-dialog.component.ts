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
    <dialog #dialog closedby="any" class="m-auto max-w-5xl rounded-lg p-3 drop-shadow-2xl drop-shadow-gray-400">
      <input type="text" placeholder="Filter Methods" class="p-1 w-full border-none" #filterInput
             (input)="filter.set(filterInput.value)">
      <app-table class="max-h-96 overflow-y-auto block" [columns]="columns" [data]="persistedMethods()" [filter]="filter()"
                 [extractId]="method => method.id"
                 [defaultSort]="defaultSort" (rowClicked)="onRowClicked($event)"></app-table>
    </dialog>
  `,
})
export class LoadMethodDialogComponent {
  store = inject(Store);
  persistedMethodsService = inject(PersistedMethodService);
  @ViewChild('dialog') private dialog?: ElementRef<HTMLDialogElement>;
  protected persistedMethods = signal<PersistedMethod[]>([]);
  protected filter = signal<string | undefined>(undefined);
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
    this.store.dispatch(MethodEditorActions.persistedMethodSelected({content: persistedMethod.method_content, tags: persistedMethod.tags}));
    this.close();
  }
}
