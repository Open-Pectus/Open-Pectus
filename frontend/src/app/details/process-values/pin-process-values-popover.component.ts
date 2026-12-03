import { Component, input, output, signal } from '@angular/core';
import { ProcessValue } from '../../api';

@Component({
  imports: [],
  selector: 'app-pin-process-values-popover',
  template: `
    <button popovertarget="pin-process-values" class="flex items-center gap-1 px-2 bg-gray-50 border-gray-300 border rounded-sm h-8">
      <span class="codicon codicon-pinned"></span>
      Pin
    </button>
    <div popover="auto" id="pin-process-values" class="mt-1.5 px-4 py-3 rounded-lg border-gray-400 border drop-shadow-2xl drop-shadow-gray-400"
         style="position-area: bottom span-left">
      <div class="flex flex-col">
        <h2 class="font-semibold mb-1">Pin process values:</h2>
        @for (processValue of processValues(); track processValue.name) {
          <label class="flex items-center cursor-pointer">
            <input type="checkbox" (change)="onCheckChanged(processValue.name, checkbox.checked)" #checkbox
                   [checked]="checkedNames().includes(processValue.name)"
                   [class.codicon-pass]="checkbox.checked" [class.codicon-circle-large]="!checkbox.checked"
                   class="w-5 mr-2 text-xl! appearance-none font-bold codicon cursor-pointer">
            {{ processValue.name }}
          </label>
        }
      </div>
    </div>
  `,
})
export class PinProcessValuesPopoverComponent {
  readonly processValues = input.required<ProcessValue[]>();
  readonly changed = output<string[]>();
  protected readonly checkedNames = signal<string[]>([]);

  protected onCheckChanged(toggledName: string, checked: boolean) {
    if(checked) {
      this.checkedNames.update(checkedNames => [...checkedNames, toggledName]);
    } else {
      this.checkedNames.update(checkedNames => checkedNames.filter(checkedName => checkedName !== toggledName));
    }
    this.changed.emit(this.checkedNames());
  }
}
