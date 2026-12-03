import { ChangeDetectionStrategy, Component, computed, inject, OnDestroy, OnInit, signal } from '@angular/core';
import { Store } from '@ngrx/store';
import { ProcessValueCommand } from '../../api';
import { CollapsibleElementComponent } from '../../shared/collapsible-element.component';
import { ToggleButtonComponent } from '../../shared/toggle-button.component';
import { UtilMethods } from '../../shared/util-methods';
import { DetailsActions } from '../ngrx/details.actions';
import { DetailsSelectors } from '../ngrx/details.selectors';
import { ProcessValuesActions } from './ngrx/process-values.actions';
import { ProcessValueCommandsComponent } from './process-value-commands.component';
import { PvAndPosition } from './process-value.component';
import { ProcessValuesCategorizedComponent } from './process-values-categorized.component';
import { PinProcessValuesPopoverComponent } from './pin-process-values-popover.component';

@Component({
  selector: 'app-process-values',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [
    CollapsibleElementComponent,
    ProcessValueCommandsComponent,
    ToggleButtonComponent,
    ProcessValuesCategorizedComponent,
    PinProcessValuesPopoverComponent
  ],
  template: `
    <app-collapsible-element [name]="'Process Values'" (collapseStateChanged)="collapsed = $event" [codiconName]="'codicon-dashboard'">
      <app-pin-process-values-popover buttons [processValues]="processValues()"
                                      (changed)="onPinnedChanged($event)"></app-pin-process-values-popover>
      <app-toggle-button [label]="'All'" buttons [checked]="allProcessValues()"
                         (changed)="onToggleAllProcessValues($event)"/>
      @if (!collapsed) {
        <div class="py-2 px-1 lg:px-2" content>
          <app-process-values-categorized [processValues]="processValues()" [pinnedProcessValues]="pinnedProcessValues()"
                                          (openCommands)="onOpenCommands($event)"/>
        </div>
      }

      @if (showCommands) {
        <app-process-value-commands popover class="absolute p-0 block overflow-visible"
                                    [processValueCommands]="pvAndPositionForPopover?.processValue?.commands"
                                    (shouldClose)="onCloseCommands($event)"
                                    [style.left.px]="pvAndPositionForPopover?.position?.x"
                                    [style.top.px]="pvAndPositionForPopover?.position?.y"/>
      }
    </app-collapsible-element>
  `,
})
export class ProcessValuesComponent implements OnInit, OnDestroy {
  protected showCommands = false;
  protected pvAndPositionForPopover?: PvAndPosition;
  protected collapsed = false;
  private store = inject(Store);
  protected readonly allProcessValues = this.store.selectSignal(DetailsSelectors.allProcessValues);
  protected readonly processValues = this.store.selectSignal(DetailsSelectors.processValues);
  protected readonly pinnedProcessValueNames = signal<string[]>([]);
  protected readonly pinnedProcessValues = computed(() => {
    return this.processValues().filter(processValue => this.pinnedProcessValueNames().includes(processValue.name));
  });

  ngOnInit() {
    this.store.dispatch(ProcessValuesActions.processValuesComponentInitialized());
  }

  ngOnDestroy() {
    this.store.dispatch(ProcessValuesActions.processValuesComponentDestroyed());
  }

  onToggleAllProcessValues(checked: boolean) {
    this.store.dispatch(DetailsActions.toggleAllProcessValues({allProcessValues: checked}));
  }

  onCloseCommands(command?: ProcessValueCommand) {
    this.showCommands = false;
    if(command === undefined || this.pvAndPositionForPopover === undefined) return;
    this.store.dispatch(ProcessValuesActions.processValueCommandClicked(
      {processValueName: this.pvAndPositionForPopover.processValue.name, command: command},
    ));
  }

  onOpenCommands(pvAndPosition: PvAndPosition) {
    if(UtilMethods.isMobile) pvAndPosition.position.x = window.innerWidth / 2;
    this.pvAndPositionForPopover = pvAndPosition;
    this.showCommands = true;
  }

  protected onPinnedChanged(checkedNames: string[]) {
    this.pinnedProcessValueNames.set(checkedNames);
  }
}
