import { Component, ElementRef, inject, signal, ViewChild } from '@angular/core';
import { TableColumn, TableComponent } from '../../shared/table.component';
import { PersistedMethod, PersistedMethodService } from '../../api';
import { MethodEditorActions } from './ngrx/method-editor.actions';
import { Store } from '@ngrx/store';

@Component({
  imports: [
    TableComponent
  ],
  selector: 'app-load-method-dialog',
  template: `
    <dialog #dialog closedby="any" class="m-auto max-w-5xl max-h-96">
      <app-table [columns]="columns" [data]="persistedMethods()" [extractId]="method => method.id"
                 (rowClicked)="onRowClicked($event)"></app-table>
    </dialog>
  `,
})
export class LoadMethodDialogComponent {
  store = inject(Store);
  persistedMethodsService = inject(PersistedMethodService);
  @ViewChild('dialog') private dialog?: ElementRef<HTMLDialogElement>;
  persistedMethods = signal<PersistedMethod[]>([]);
  protected readonly columns = [
    {
      header: 'Process Unit Name',
      key: 'process_unit_name',
    },
    {
      header: 'Save Date',
      key: 'save_timestamp',
      isDate: true,
    },
    {
      header: 'Tags',
      key: 'tags',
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
    this.store.dispatch(MethodEditorActions.persistedMethodSelected({content: persistedMethod.method_content}));
    this.close();
  }
}
