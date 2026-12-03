import { ChangeDetectionStrategy, Component, inject, input, output } from '@angular/core';
import { Store } from '@ngrx/store';
import { ProcessValue, TagDirection } from '../../api';
import { DetailsSelectors } from '../ngrx/details.selectors';
import { ProcessValueComponent, PvAndPosition } from './process-value.component';
import { TagDirectionPipe } from './tag-direction.pipe';

@Component({
  selector: 'app-process-values-categorized',
  imports: [ProcessValueComponent, TagDirectionPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (pinnedProcessValues()?.length) {
      <div class="flex gap-2 items-start flex-wrap  mb-2">
        @for (pinnedProcessValue of pinnedProcessValues(); track pinnedProcessValue.name) {
          <app-process-value [processValue]="pinnedProcessValue"
                             (openCommands)="openCommands.emit($event)"/>
        }
        <div class="w-full bg-slate-300 h-0.5"></div>
      </div>
    }
    @if (allProcessValues()) {
      <div class="flex flex-col gap-4 -mt-1">
        @for (direction of tagDirections; track direction) {
          <div>
            <span class="font-bold text-lg">{{ direction | tagDirection }}:</span>
            <div class="flex gap-2 items-start flex-wrap mt-1">
              @for (processValue of getProcessValuesOfCategory(direction); track processValue.name) {
                <app-process-value [processValue]="processValue"
                                   (openCommands)="openCommands.emit($event)"/>
              } @empty {
                No process values for this category
              }
            </div>
          </div>
        }
      </div>
    } @else {
      <div class="flex gap-2 items-start flex-wrap">
        @for (processValue of processValues(); track processValue.name) {
          <app-process-value [processValue]="processValue"
                             (openCommands)="openCommands.emit($event)"/>
        } @empty {
          <div class="m-auto">No process values available</div>
        }
      </div>
    }
  `
})
export class ProcessValuesCategorizedComponent {
  readonly processValues = input<ProcessValue[]>();
  readonly pinnedProcessValues = input<ProcessValue[]>();
  readonly openCommands = output<PvAndPosition>();
  protected readonly tagDirections: TagDirection[] = ['input', 'output', 'na', 'unspecified'];
  protected readonly Object = Object;
  private store = inject(Store);
  protected readonly allProcessValues = this.store.selectSignal(DetailsSelectors.allProcessValues);


  protected getProcessValuesOfCategory(direction: string) {
    const processValues = this.processValues()?.filter(processValue => processValue.direction === direction) ?? [];
    processValues.sort((a, b) => a.name.localeCompare(b.name));
    return processValues;
  }
}
