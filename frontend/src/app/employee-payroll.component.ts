import { CommonModule } from '@angular/common';
import { Component, ElementRef, EventEmitter, Input, OnChanges, Output, SimpleChanges, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { LocalizationService } from './localization.service';
import { AbaRecordTableComponent, type AbaRecordTableActionEvent, type AbaRecordTableColumn, type AbaRecordTableRow } from './shared/ui/aba-record-table.component';
import { AbaFilterBarComponent } from './shared/ui/aba-filter-bar.component';
import { AbaSearchFieldComponent } from './shared/ui/aba-search-field.component';
import { ApiService, DriverTripRow, EmployeePayrollRecord, EmployeeRecord, HrAbsenceSummary, HrAttendanceRecord, HrLeaveBalance, HrLeaveRequest, HrShift, TransportEntitlement } from './api.service';
import { requireNonBlank } from './confirmation-guard';
import { DEFAULT_DAILY_DIVISOR, dailyDivisorFromSettings, transportEnabledFromSettings } from './transport-settings';

@Component({
  selector: 'aba-employee-payroll',
  standalone: true,
  imports: [CommonModule, FormsModule, AbaRecordTableComponent, AbaFilterBarComponent, AbaSearchFieldComponent],
  template: `
    <section class="panel employee-panel" [attr.lang]="language" [attr.dir]="language === 'ar' ? 'rtl' : 'ltr'" [attr.data-mobile-section]="mobileSection">
      <div class="section-head">
        <div>
          <h2>{{ t('ui.m_4h0vw6') }}</h2>
          <p>{{ t('ui.m_3j518t') }}</p>
        </div>
        <span class="count">{{ employees.length }} {{ t('ui.m_3zsc2') }}</span>
      </div>

      @if (error) { <p class="error" role="alert">{{ error }}</p> }
      @if (message) { <p class="notice success-notice" role="status">{{ message }}</p> }

      <nav class="mobile-hr-nav" [class.with-hr]="hrEnabled" [attr.aria-label]="t('ui.m_1ntfciq')">
        <button type="button" [class.active]="mobileSection === 'employees'" [attr.aria-current]="mobileSection === 'employees' ? 'page' : null" (click)="setMobileSection('employees')">{{ t('ui.m_1whxhp7') }}</button>
        <button type="button" [class.active]="mobileSection === 'prepare'" [attr.aria-current]="mobileSection === 'prepare' ? 'page' : null" (click)="setMobileSection('prepare')">{{ t('ui.m_12qqxbq') }}</button>
        <button type="button" [class.active]="mobileSection === 'history'" [attr.aria-current]="mobileSection === 'history' ? 'page' : null" (click)="setMobileSection('history')">{{ t('ui.m_g4qggl') }}</button>
        @if (hrEnabled) {
        <button type="button" [class.active]="mobileSection === 'hr'" [attr.aria-current]="mobileSection === 'hr' ? 'page' : null" (click)="setMobileSection('hr')">{{ t('hrCenter.nav') }}</button>
        }
      </nav>

      <section class="employee-workspace" data-mobile-pane="employees">
        <div class="employee-form-shell" [class.is-open]="employeeFormOpen">
          <button #employeeFormToggle class="employee-form-toggle" type="button" [attr.aria-expanded]="employeeFormOpen" aria-controls="employee-profile-form" (click)="toggleEmployeeForm()">
            <span>{{ employeeFormOpen ? t('ui.m_2nnp9j') : editingEmployeeId ? t('ui.m_1hn4613') : t('ui.m_1xic4vk') }}</span>
            <span aria-hidden="true">{{ employeeFormOpen ? '−' : '+' }}</span>
          </button>
          <form id="employee-profile-form" class="employee-form" (ngSubmit)="saveEmployee()">
        <label>{{ t('ui.m_eqdww') }}
          <input name="employeeName" maxlength="160" autocomplete="off" required [disabled]="busy" [(ngModel)]="employeeName">
        </label>
        <label>{{ t('ui.m_jtu0fd') }}
          <input name="employeeCode" maxlength="40" autocomplete="off" [disabled]="busy" [(ngModel)]="employeeCode">
        </label>
        <label>{{ t('ui.m_112c7vo') }}
          <input name="employeeEmail" type="email" maxlength="254" autocomplete="off" [disabled]="busy" [(ngModel)]="employeeEmail">
        </label>
        <label>{{ t('ui.m_n9dt9n') }}
          <input name="employeePhone" maxlength="32" autocomplete="off" [disabled]="busy" [(ngModel)]="employeePhone">
        </label>
        <label>{{ t('ui.m_fcawum') }}
          <input name="employeeDepartment" maxlength="120" autocomplete="off" [disabled]="busy" [(ngModel)]="employeeDepartment">
        </label>
        <label>{{ t('ui.m_qfhcd5') }}
          <input name="employeeJobTitle" maxlength="120" autocomplete="off" [disabled]="busy" [(ngModel)]="employeeJobTitle">
        </label>
        @if (transportEnabled) {
        <label class="check-row">{{ t('ui.employees.transport.driverTag') }}
          <input name="employeeIsDriver" type="checkbox" [disabled]="busy" [(ngModel)]="employeeIsDriver">
        </label>
        }
        <label>{{ t('ui.employees.wageBasis.label') }}
          <select name="employeeWageBasis" [disabled]="busy" [(ngModel)]="employeeWageBasis">
            <option value="monthly">{{ t('ui.employees.wageBasis.monthly') }}</option>
            <option value="daily">{{ t('ui.employees.wageBasis.daily') }}</option>
            @if (transportEnabled || employeeWageBasis === 'per_trip') {
            <option value="per_trip" [disabled]="!transportEnabled">{{ t('ui.employees.wageBasis.perTrip') }}</option>
            }
          </select>
        </label>
        @if (transportEnabled && employeeWageBasis === 'per_trip') {
        <label>{{ t('ui.employees.wageBasis.tripWage') }} · {{ currencyCode }}
          <input name="employeeTripWage" type="number" inputmode="decimal" min="0.01" step="0.01" required [disabled]="busy" [(ngModel)]="employeeTripWage">
        </label>
        }
        <label>{{ t('ui.m_fzbln8') }} · {{ currencyCode }}
          <input name="employeeMonthlySalary" type="number" inputmode="decimal" min="0.01" step="0.01" required [disabled]="busy" [(ngModel)]="employeeMonthlySalary">
        </label>
        <div class="form-actions">
          <button class="primary" type="submit" [disabled]="busy || !employeeName.trim() || !employeeSalaryValid || !employeeWageValid">
            {{ editingEmployeeId ? t('ui.m_suv5n') : t('ui.m_ze7lpa') }}
          </button>
          @if (editingEmployeeId) {
            <button class="secondary" type="button" (click)="cancelEmployeeEdit()">{{ t('ui.m_defu9p') }}</button>
          }
        </div>
          </form>
        </div>

      @if (transportEnabled && driverTripsEmployeeId) {
      <section class="payroll-section driver-trips">
        <div class="section-head">
          <div>
            <h3>{{ t('ui.employees.driverTrips.title') }}</h3>
            <p>{{ t('ui.employees.driverTrips.hint') }}</p>
          </div>
          <span class="count">{{ filteredDriverTrips.length }}</span>
        </div>
        <div class="trip-filters">
          <label>{{ t('ui.employees.driverTrips.from') }}
            <input type="date" name="tripFrom" [disabled]="busy" [(ngModel)]="tripFrom">
          </label>
          <label>{{ t('ui.employees.driverTrips.to') }}
            <input type="date" name="tripTo" [disabled]="busy" [(ngModel)]="tripTo">
          </label>
        </div>
        <div class="entitlement-list">
          @for (row of filteredDriverTrips; track row.invoice_id) {
          <article class="entitlement-row trip-row">
            <div class="entitlement-main">
              <strong>{{ row.customer_name }}</strong>
              <span>{{ t('ui.employees.driverTrips.invoice') }} {{ row.invoice_number }} · {{ (row.issue_date ?? '').slice(0, 10) }}</span>
              <span>{{ row.trips }} {{ row.unit_name }} — {{ t('ui.employees.driverTrips.due') }} {{ row.due }} {{ row.currency_code }} · {{ t('ui.employees.driverTrips.paid') }} {{ row.paid }} · {{ t('ui.employees.driverTrips.remaining') }} {{ row.remaining }}</span>
            </div>
            <span class="count">{{ driverTripStatusLabel(row) }}</span>
          </article>
          } @empty {
          <p class="empty">{{ t('ui.employees.driverTrips.empty') }}</p>
          }
        </div>
      </section>
      }

      <div class="employee-tools">
        <aba-filter-bar [filterLabel]="t('ui.m_11q6v6c')" [clearLabel]="t('ui.m_1np7zc4')" [filterSummary]="employeeSearch" [hasActiveFilter]="employeeSearch.trim() !== ''" (clear)="employeeSearch = ''"><aba-search-field name="employeeSearch" [ariaLabel]="t('ui.m_k10p5m')" [placeholder]="t('ui.m_1s1lu82')" [placeholderNarrow]="t('ui.m_11ucx5t')" [clearLabel]="t('ui.m_4k8q2zr')" [(ngModel)]="employeeSearch" /></aba-filter-bar>
        <span class="count">{{ filteredEmployees.length }} {{ t('ui.m_1jg5410') }}</span>
      </div>
      @if (transportEnabled) {
      <div class="employee-driver-filter">
        <button class="driver-filter" type="button" [attr.aria-pressed]="driversOnly" (click)="driversOnly = !driversOnly">{{ t('ui.employees.transport.driversOnly') }}</button>
      </div>
      }

      <aba-record-table [ariaLabel]="t('ui.m_1isrfeo')" [columns]="employeeTableColumns" [rows]="employeeTableRows" [loading]="busy && !employees.length" [loadingDescription]="t('ui.m_zwe2q6')" [actionsHeading]="t('ui.m_1dbhmlo')" [emptyTitle]="t('ui.m_q8ks9z')" [emptyDescription]="employeeSearch.trim() ? t('ui.m_mdi6vd') : t('ui.m_ej4qvb')" (rowAction)="onEmployeeRecordAction($event)" />
      </section>

      <section class="payroll-section payroll-preparation" data-mobile-pane="prepare">
        <div class="section-head">
          <div>
            <h3 #prepareHeading tabindex="-1">{{ editingPayrollId ? t('ui.m_12xyelk') : t('ui.m_79zkdd') }}</h3>
            <p>{{ t('ui.m_1vnth1i') }}</p>
          </div>
        </div>
        <form class="payroll-form" (ngSubmit)="savePayroll()">
          <label>{{ t('ui.m_18mgrmo') }}
            <select name="payrollEmployeeId" required [disabled]="busy || !!editingPayrollId" [(ngModel)]="payrollEmployeeId">
              <option value="">{{ t('ui.m_ph5hp0') }}</option>
              @for (employee of employees; track employee.id) {
                <option [value]="employee.id" [disabled]="!employee.is_active">{{ employee.name }} · {{ employee.employee_code || t('ui.m_7yrjle') }}</option>
              }
            </select>
          </label>
          <label>{{ t('ui.m_jcps75') }}
            <input name="payrollPeriod" type="month" required [disabled]="busy || !!editingPayrollId" [(ngModel)]="payrollPeriod">
          </label>
          @if (selectedPayrollEmployee?.wage_basis === 'per_trip') {
          <label>{{ t('ui.employees.wageBasis.trips') }}
            <input name="payrollTrips" type="number" inputmode="numeric" min="0" step="1" required [disabled]="busy || !!editingPayrollId" [(ngModel)]="payrollTrips">
          </label>
          @if (selectedPayrollEmployee?.trip_wage) {
          <p class="field-hint">{{ t('ui.employees.wageBasis.tripWage') }}: <bdi dir="ltr">{{ selectedPayrollEmployee?.trip_wage }} {{ currencyCode }}</bdi></p>
          }
          }
          @if (selectedPayrollEmployee?.wage_basis === 'daily') {
          <label>{{ t('ui.employees.wageBasis.workDays') }}
            <input name="payrollWorkDays" type="number" inputmode="numeric" min="0" max="31" step="1" required [disabled]="busy || !!editingPayrollId" [(ngModel)]="payrollWorkDays">
          </label>
          <p class="field-hint">{{ t('ui.employees.wageBasis.daily') }}: <bdi dir="ltr">{{ dailyWageOf(selectedPayrollEmployee!) }} {{ currencyCode }}</bdi></p>
          }
          <label>{{ t('ui.m_v1202z') }}
            <input name="payrollAllowances" type="number" inputmode="decimal" min="0" step="0.01" required [disabled]="busy" [(ngModel)]="payrollAllowances">
          </label>
          <label>{{ t('ui.m_1xj0rsd') }}
            <input name="payrollBonuses" type="number" inputmode="decimal" min="0" step="0.01" required [disabled]="busy" [(ngModel)]="payrollBonuses">
          </label>
          <label>{{ t('ui.m_oxttnb') }}
            <input name="payrollDeductions" type="number" inputmode="decimal" min="0" step="0.01" required [disabled]="busy" [(ngModel)]="payrollDeductions">
          </label>
          <div class="form-actions">
            <button class="primary" type="submit" [disabled]="busy || !payrollEmployeeId || !payrollPeriod">
              {{ editingPayrollId ? t('ui.m_1ygqune') : t('ui.m_1rnrnw5') }}
            </button>
            @if (editingPayrollId) {
              <button class="secondary" type="button" (click)="cancelPayrollEdit()">{{ t('ui.m_pw64as') }}</button>
            }
          </div>
        </form>
        <div class="notice warning-notice">
          {{ t('ui.m_1giayo7') }}
        </div>
      </section>

      @if (transportEnabled && entitlements.length) {
      <section class="payroll-section entitlement-queue" data-mobile-pane="history">
        <div class="section-head">
          <div>
            <h3>{{ t('ui.employees.transportEntitlements.title') }}</h3>
            <p>{{ t('ui.employees.transportEntitlements.hint') }}</p>
          </div>
          <span class="count">{{ entitlements.length }}</span>
        </div>
        <div class="entitlement-list">
          @for (item of entitlements; track item.invoice_id) {
            <article class="entitlement-row">
              <div class="entitlement-main">
                <strong>{{ item.driver_name || '—' }}</strong>
                <span>{{ t('ui.employees.transportEntitlements.invoice') }} <bdi dir="ltr">{{ item.invoice_number }}</bdi>@if (item.issue_date) { · <bdi dir="ltr">{{ item.issue_date }}</bdi> }</span>
                <span><bdi dir="ltr">{{ item.trips }}</bdi> {{ item.unit_name }} × <bdi dir="ltr">{{ item.trip_wage ?? '—' }} {{ item.currency_code }}</bdi> = <bdi dir="ltr">{{ item.amount ?? '—' }} {{ item.currency_code }}</bdi></span>
              </div>
              <label class="entitlement-period">{{ t('ui.employees.transportEntitlements.period') }}
                <input type="month" [name]="'entitlementPeriod-' + item.invoice_id" [(ngModel)]="entitlementPeriods[item.invoice_id]" [disabled]="busy">
              </label>
              <div class="entitlement-actions">
                <button class="primary" type="button" (click)="confirmEntitlement(item)" [disabled]="busy">{{ t('ui.employees.transportEntitlements.confirm') }}</button>
                <button class="secondary" type="button" (click)="dismissEntitlement(item)" [disabled]="busy">{{ t('ui.employees.transportEntitlements.dismiss') }}</button>
              </div>
            </article>
          }
        </div>
      </section>
      }

      <section class="payroll-section payroll-history" data-mobile-pane="history">
        <div class="section-head">
          <div>
            <h3 #historyHeading tabindex="-1">{{ t('ui.m_1lg62or') }}</h3>
            <p>{{ t('ui.m_1dtta9v') }}</p>
          </div>
          <span class="count">{{ payrollRecords.length }} {{ t('ui.m_189ya4o') }}</span>
        </div>
        <aba-filter-bar variant="selects" [foldExtras]="true" [filterLabel]="t('ui.m_11q6v6c')" [clearLabel]="t('ui.m_1np7zc4')" [filterSummary]="payrollFilterPeriod ? t('ui.m_r58gmw') + ': ' + payrollFilterPeriod : ''" [hasActiveFilter]="payrollFilterPeriod !== ''" (clear)="clearPayrollPeriodFilter()">
          <div filterExtras class="payroll-history-filter">
            <label>{{ t('ui.m_r58gmw') }}
              <input name="payrollFilterPeriod" type="month" [(ngModel)]="payrollFilterPeriod" (change)="loadEmployeesAndPayroll()">
            </label>
          </div>
        </aba-filter-bar>
        <aba-record-table [ariaLabel]="t('ui.m_1p3jv9d')" [columns]="payrollTableColumns" [rows]="payrollTableRows" [loading]="busy && !payrollRecords.length" [loadingDescription]="t('ui.m_1vhhn22')" [emptyTitle]="t('ui.m_kvx8t8')" [emptyDescription]="t('ui.m_1yak0g9')" [actionsHeading]="t('ui.m_1dbhmlo')" (rowAction)="onPayrollRecordAction($event)" />
        @if (selfApprovalCandidate) {
          <section class="self-approval-box" role="group" [attr.aria-label]="t('hrCenter.selfApproval.title')">
            <h4>{{ t('hrCenter.selfApproval.title') }}</h4>
            <p>{{ t('hrCenter.selfApproval.explain') }}</p>
            <p><bdi>{{ selfApprovalCandidate.employee_name }}</bdi> · <bdi dir="ltr">{{ selfApprovalCandidate.period }}</bdi> · <bdi dir="ltr">{{ selfApprovalCandidate.net_pay }} {{ currencyCode }}</bdi></p>
            <div class="hr-actions">
              <button class="primary" type="button" [disabled]="busy" (click)="confirmSelfApproval()">{{ t('hrCenter.selfApproval.confirm') }}</button>
              <button class="secondary" type="button" [disabled]="busy" (click)="cancelSelfApproval()">{{ t('hrCenter.selfApproval.cancel') }}</button>
            </div>
          </section>
        }
        @if (selectedPayroll) {
          <section class="payslip-detail" [attr.aria-label]="t('app.payslip.title')">
            <div class="payslip-head">
              <h4>{{ t('app.payslip.title') }} · <bdi>{{ selectedPayroll.employee_name }}</bdi></h4>
              <button class="secondary" type="button" (click)="selectedPayroll = null">{{ t('ui.m_1whnkun') }}</button>
            </div>
            <dl class="payslip-lines">
              <div><dt>{{ t('ui.m_ziwhp0') }}</dt><dd>{{ selectedPayroll.period }}</dd></div>
              @if (selectedPayroll.trips !== null) {
              <div><dt>{{ t('ui.employees.wageBasis.trips') }}</dt><dd>{{ selectedPayroll.trips }}</dd></div>
              }
              @if (selectedPayroll.work_days !== null) {
              <div><dt>{{ t('ui.employees.wageBasis.workDays') }}</dt><dd>{{ selectedPayroll.work_days }}</dd></div>
              }
              <div><dt>{{ t('ui.m_7go201') }}</dt><dd><bdi dir="ltr">{{ selectedPayroll.base_salary }} {{ currencyCode }}</bdi></dd></div>
              <div><dt>{{ t('ui.m_s8dmdz') }}</dt><dd><bdi dir="ltr">{{ selectedPayroll.allowances }} + {{ selectedPayroll.bonuses }} {{ currencyCode }}</bdi></dd></div>
              <div><dt>{{ t('ui.m_oxttnb') }}</dt><dd><bdi dir="ltr">{{ selectedPayroll.deductions }} {{ currencyCode }}</bdi></dd></div>
              <div><dt>{{ t('ui.m_rym52c') }}</dt><dd><bdi dir="ltr">{{ selectedPayroll.net_pay }} {{ currencyCode }}</bdi></dd></div>
              @if (selectedPayroll.paid_amount && selectedPayroll.paid_amount !== '0.00') {
              <div><dt>{{ t('ui.employees.partialPayment.paidSoFar') }}</dt><dd><bdi dir="ltr">{{ selectedPayroll.paid_amount }} {{ currencyCode }}</bdi></dd></div>
              <div><dt>{{ t('ui.employees.partialPayment.remaining') }}</dt><dd><bdi dir="ltr">{{ selectedPayroll.remaining_amount }} {{ currencyCode }}</bdi></dd></div>
              }
              <div><dt>{{ t('ui.m_jnmvwl') }}</dt><dd>{{ payrollStatusLabel(selectedPayroll.status) }}</dd></div>
              <div><dt>{{ t('ui.m_y96e6r') }}</dt><dd>{{ formatPayrollPayoutDate(selectedPayroll.paid_at) }}</dd></div>
            </dl>
            @if (selectedPayroll.status === 'approved') {
            <form class="partial-pay-form" (ngSubmit)="payPart(selectedPayroll)">
              <label>{{ t('ui.employees.partialPayment.amount') }}
                <input name="partialPayAmount" type="number" inputmode="decimal" min="0.01" step="0.01" required [disabled]="busy" [(ngModel)]="partialPayAmount">
              </label>
              <button class="primary" type="submit" [disabled]="busy || !partialPayAmount">{{ t('ui.employees.partialPayment.payPart') }}</button>
              <p class="field-hint">{{ t('ui.employees.partialPayment.hint') }}</p>
            </form>
            }
          </section>
        }
      </section>

      @if (hrEnabled) {
      <section class="payroll-section hr-pane" data-mobile-pane="hr">
        <div class="section-head">
          <div>
            <h3>{{ t('hrCenter.title') }}</h3>
            <p>{{ t('hrCenter.hint') }}</p>
          </div>
        </div>

        <h4 class="hr-subhead">{{ t('hrCenter.shift.title') }}</h4>
        <form class="hr-form" (ngSubmit)="saveHrShift()">
          <label>{{ t('hrCenter.shift.start') }}
            <input name="hrShiftStart" type="time" required [disabled]="busy" [(ngModel)]="hrShiftStart">
          </label>
          <label>{{ t('hrCenter.shift.end') }}
            <input name="hrShiftEnd" type="time" required [disabled]="busy" [(ngModel)]="hrShiftEnd">
          </label>
          <button class="primary" type="submit" [disabled]="busy">{{ t('hrCenter.shift.save') }}</button>
        </form>

        <h4 class="hr-subhead">{{ t('hrCenter.qr.title') }}</h4>
        <p class="muted">{{ t('hrCenter.qr.hint') }}</p>
        @if (hrQrPath) {
          <p class="hr-qr-link"><bdi dir="ltr">{{ hrQrPath }}</bdi></p>
          <div class="hr-actions">
            <a class="secondary hr-open-link" [href]="hrQrPath" target="_blank" rel="noopener">{{ t('hrCenter.qr.open') }}</a>
            <button class="secondary" type="button" [disabled]="busy" (click)="regenerateHrQr()">{{ t('hrCenter.qr.regenerate') }}</button>
          </div>
        } @else {
          <button class="primary" type="button" [disabled]="busy" (click)="regenerateHrQr()">{{ t('hrCenter.qr.create') }}</button>
        }

        <h4 class="hr-subhead">{{ t('hrCenter.attendance.today') }}</h4>
        @if (hrAttendance.length) {
          <ul class="hr-list">
            @for (record of hrAttendance; track record.id) {
              <li>
                <span><bdi>{{ record.employee_name }}</bdi> · {{ hrAttendanceStatusLabel(record.status) }}@if (record.source === 'qr') { · {{ t('hrCenter.attendance.viaQr') }} }</span>
                @if (record.status === 'pending') {
                  <span class="hr-actions">
                    <button class="primary" type="button" [disabled]="busy" (click)="decideHrAttendance(record, 'approve')">{{ t('hrCenter.decide.approve') }}</button>
                    <button class="secondary" type="button" [disabled]="busy" (click)="decideHrAttendance(record, 'reject')">{{ t('hrCenter.decide.reject') }}</button>
                  </span>
                }
              </li>
            }
          </ul>
        } @else { <p class="muted">{{ t('hrCenter.attendance.empty') }}</p> }

        <h4 class="hr-subhead">{{ t('hrCenter.absence.title') }}</h4>
        <form class="hr-form" (ngSubmit)="recordHrAbsence()">
          <label>{{ t('hrCenter.absence.employee') }}
            <select name="hrAbsenceEmployeeId" required [disabled]="busy" [(ngModel)]="hrAbsenceEmployeeId">
              @for (employee of employees; track employee.id) {
                @if (employee.is_active) { <option [value]="employee.id">{{ employee.name }}</option> }
              }
            </select>
          </label>
          <label>{{ t('hrCenter.absence.date') }}
            <input name="hrAbsenceDate" type="date" required [disabled]="busy" [(ngModel)]="hrAbsenceDate">
          </label>
          <button class="primary" type="submit" [disabled]="busy || !hrAbsenceEmployeeId || !hrAbsenceDate">{{ t('hrCenter.absence.record') }}</button>
        </form>
        @if (hrAbsenceSummary && hrAbsenceSummary.employees.length) {
          <p class="muted">{{ t('hrCenter.absence.referenceTitle') }} · <bdi dir="ltr">{{ hrAbsenceSummary.period }}</bdi></p>
          <ul class="hr-list">
            @for (row of hrAbsenceSummary.employees; track row.employee_id) {
              <li><span><bdi>{{ row.employee_name }}</bdi></span><span>{{ row.absent_days }} {{ t('hrCenter.absence.days') }}</span></li>
            }
          </ul>
          <p class="field-hint">{{ t('hrCenter.absence.referenceHint') }}</p>
        }

        <h4 class="hr-subhead">{{ t('hrCenter.leave.title') }}</h4>
        <form class="hr-form" (ngSubmit)="createHrLeave()">
          <label>{{ t('hrCenter.leave.employee') }}
            <select name="hrLeaveEmployeeId" required [disabled]="busy" [(ngModel)]="hrLeaveEmployeeId">
              @for (employee of employees; track employee.id) {
                @if (employee.is_active) { <option [value]="employee.id">{{ employee.name }}</option> }
              }
            </select>
          </label>
          <label>{{ t('hrCenter.leave.typeLabel') }}
            <select name="hrLeaveType" required [disabled]="busy" [(ngModel)]="hrLeaveType">
              <option value="annual">{{ t('hrCenter.leave.type.annual') }}</option>
              <option value="sick">{{ t('hrCenter.leave.type.sick') }}</option>
              <option value="unpaid">{{ t('hrCenter.leave.type.unpaid') }}</option>
            </select>
          </label>
          <label>{{ t('hrCenter.leave.start') }}
            <input name="hrLeaveStart" type="date" required [disabled]="busy" [(ngModel)]="hrLeaveStart">
          </label>
          <label>{{ t('hrCenter.leave.end') }}
            <input name="hrLeaveEnd" type="date" required [disabled]="busy" [(ngModel)]="hrLeaveEnd">
          </label>
          <button class="primary" type="submit" [disabled]="busy || !hrLeaveEmployeeId || !hrLeaveStart || !hrLeaveEnd">{{ t('hrCenter.leave.record') }}</button>
        </form>
        @if (hrPendingLeave.length) {
          <ul class="hr-list">
            @for (request of hrPendingLeave; track request.id) {
              <li>
                <span><bdi>{{ request.employee_name }}</bdi> · {{ hrLeaveTypeLabel(request.leave_type) }} · <bdi dir="ltr">{{ request.start_date }}</bdi> → <bdi dir="ltr">{{ request.end_date }}</bdi> ({{ request.days }})</span>
                <span class="hr-actions">
                  <button class="primary" type="button" [disabled]="busy" (click)="decideHrLeave(request, 'approve')">{{ t('hrCenter.decide.approve') }}</button>
                  <button class="secondary" type="button" [disabled]="busy" (click)="decideHrLeave(request, 'reject')">{{ t('hrCenter.decide.reject') }}</button>
                </span>
              </li>
            }
          </ul>
        }
        @if (hrBalances.length) {
          <h4 class="hr-subhead">{{ t('hrCenter.balance.title') }}</h4>
          <ul class="hr-list">
            @for (balance of hrBalances; track balance.employee_id) {
              <li>
                <span><bdi>{{ balance.employee_name }}</bdi></span>
                <span>{{ t('hrCenter.balance.annual') }}: {{ balance.annual_remaining }} / {{ balance.annual_limit + balance.annual_carryover }} · {{ t('hrCenter.balance.sick') }}: {{ balance.sick_limit === null ? t('hrCenter.balance.uncapped') : balance.sick_remaining }} · {{ t('hrCenter.balance.unpaid') }}: {{ balance.unpaid_used }}</span>
              </li>
            }
          </ul>
        }
      </section>
      }
    </section>
  `,
  styles: [`
    :host{display:block;min-width:0;color:var(--aba-color-text-primary,#172033)}
    .employee-panel{min-width:0;background:var(--aba-color-surface,#fff);border:1px solid var(--aba-color-border,#e5eaf1);border-radius:14px;padding:22px;margin-top:4px}
    .mobile-hr-nav{display:none}
    .employee-form-toggle{display:none}
    .section-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px;min-width:0}
    .section-head>div{min-width:0}
    .section-head h2{font-size:18px;margin:0 0 6px}
    .section-head h3{font-size:15px;margin:0 0 6px}
    .section-head p{font-size:11px;line-height:1.6;color:var(--aba-color-text-tertiary,#6b7280);margin:0}
    .count{font-size:10px;font-weight:700;color:var(--aba-color-primary,#0f766e);background:var(--aba-color-primary-soft,#ecfdf5);padding:7px 9px;border-radius:999px;white-space:nowrap}
    .primary,.secondary{border-radius:9px;padding:10px 13px;font-weight:700;font-size:12px;border:1px solid var(--aba-color-border-strong,#d1d5db);background:var(--aba-color-surface,#fff);color:var(--aba-color-text-muted,#374151);cursor:pointer}
    .primary{background:var(--aba-color-primary,#0f766e);border-color:var(--aba-color-primary,#0f766e);color:var(--aba-color-on-primary,#fff)}
    .primary:hover:not(:disabled){background:var(--aba-color-primary-strong,#115e59)}
    button:disabled{opacity:.55;cursor:not-allowed}
    input,select{width:100%;max-width:100%;min-width:0;border:1px solid var(--aba-color-border-strong,#d1d5db);border-radius:11px;background:var(--aba-color-surface,#fff);padding:11px 12px;font-size:12px;color:var(--aba-color-text-primary,#111827)}
    .error{color:var(--aba-color-danger-text,#991b1b);background:var(--aba-color-danger-soft,#fef2f2);border:1px solid var(--aba-color-danger-border,#fecaca);border-radius:10px;padding:12px;font-size:12px;line-height:1.6}
    .notice{display:flex;gap:12px;background:var(--aba-color-success-soft,#ecfdf5);border:1px solid var(--aba-color-success-border,#bbf7d0);border-radius:12px;padding:14px;margin-top:15px;color:var(--aba-color-success-text,#065f46);font-size:11px;line-height:1.6}
    .warning-notice{background:var(--aba-color-warning-soft,#fffbeb);border-color:var(--aba-color-warning-border,#fde68a);color:var(--aba-color-warning-text,#92400e)}
    .muted{font-size:12px;color:var(--aba-color-text-tertiary,#6b7280);line-height:1.7}
    .list{margin-top:14px;min-width:0}
    .list-row{display:grid;grid-template-columns:36px minmax(0,1fr) auto;align-items:center;gap:12px;padding:13px 3px;border-bottom:1px solid var(--aba-color-border-subtle,#edf0f5);min-width:0}
    .list-row:last-child{border-bottom:0}
    .grow{min-width:0;overflow-wrap:normal}
    .list-row strong{display:block;font-size:12px;overflow-wrap:normal}
    .list-row small{display:block;color:var(--aba-color-text-tertiary,#6b7280);font-size:10px;margin-top:5px;overflow-wrap:normal}
    .empty{padding:20px;text-align:center;color:var(--aba-color-text-tertiary,#9ca3af);font-size:12px}
    .employee-form,.payroll-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;min-width:0;margin:14px 0}
    .hr-subhead{font-size:13px;margin:20px 0 8px}
    .hr-form{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;align-items:end;min-width:0;margin:10px 0}
    .hr-form label{display:grid;gap:6px;font-size:11px;font-weight:700;color:var(--aba-color-text-muted,#374151)}
    .hr-list{list-style:none;margin:10px 0;padding:0;display:grid;gap:8px}
    .hr-list li{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;border:1px solid var(--aba-color-border,#e5eaf1);border-radius:10px;padding:10px 12px;font-size:12px}
    .hr-actions{display:inline-flex;gap:8px;flex-wrap:wrap}
    .hr-qr-link{font-size:12px;word-break:break-all;background:var(--aba-color-surface-subtle,#f8fafc);border:1px solid var(--aba-color-border,#e5eaf1);border-radius:10px;padding:10px 12px}
    .hr-open-link{text-decoration:none;display:inline-flex;align-items:center}
    .self-approval-box{border:1px solid var(--aba-color-warning-border,#fde68a);background:var(--aba-color-warning-soft,#fffbeb);border-radius:12px;padding:14px;margin-top:14px;font-size:12px;line-height:1.7}
    .self-approval-box h4{margin:0 0 6px;font-size:13px}
    .employee-form label,.payroll-form label,.employee-tools label{display:grid;gap:5px;min-width:0;font-size:12px;font-weight:700;color:var(--aba-color-text-muted,#334155)}
    .employee-form label.check-row{display:flex;flex-direction:row;align-items:center;gap:8px}
    .employee-form label.check-row input[type="checkbox"]{width:20px;height:20px;accent-color:var(--aba-color-primary,#0f766e)}
    .employee-driver-filter{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px}
    .driver-filter{min-height:44px;padding:8px 14px;border:1px solid var(--aba-color-border,#e5eaf1);border-radius:999px;background:var(--aba-color-surface,#fff);color:var(--aba-color-text-secondary,#475569);font-size:12px;font-weight:800}
    .driver-filter[aria-pressed="true"]{border-color:var(--aba-color-primary-border,#99f6e4);background:var(--aba-color-primary-soft,#ecfdf5);color:var(--aba-color-primary-strong,#115e59)}
    .payroll-form .field-hint{font-size:11px;line-height:1.6;color:var(--aba-color-text-tertiary,#6b7280);margin:-6px 0 0}
    input,select{width:100%;max-width:100%;min-width:0}
    .form-actions{display:flex;align-items:end;flex-wrap:wrap;gap:8px}
    .employee-tools{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:end;margin:16px 0;min-width:0}
    .employee-tools .count{justify-self:end}
    .payroll-history-filter{display:grid;grid-template-columns:minmax(0,220px);gap:12px;align-items:end;margin:12px 0}
    .payslip-detail{margin-top:16px;border:1px solid var(--aba-color-border,#e5eaf1);border-radius:12px;padding:16px;background:var(--aba-color-surface-subtle,#f8fafc)}
    .payslip-head{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:12px}
    .payslip-head h4{margin:0;font-size:14px}
    .payslip-lines{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 18px;margin:0}
    .payslip-lines>div{display:flex;justify-content:space-between;gap:10px;border-bottom:1px solid var(--aba-color-border-subtle,#edf0f5);padding-bottom:8px}
    .payslip-lines dt{font-size:11px;font-weight:700;color:var(--aba-color-text-muted,#374151)}
    .payslip-lines dd{margin:0;font-size:12px;font-weight:700}
    .employee-tools label,.payroll-history-filter label{display:grid;gap:5px;min-width:0;font-size:12px;font-weight:700;color:var(--aba-color-text-muted,#334155)}
    .payroll-section{margin-top:24px;padding-top:18px;border-top:1px solid var(--aba-color-border-subtle,#e5e7eb);min-width:0}
    .entitlement-list{display:grid;gap:10px}
    .entitlement-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:12px;align-items:center;padding:12px;border:1px solid var(--aba-color-border,#e5eaf1);border-radius:14px;background:var(--aba-color-surface,#fff)}
    .entitlement-main{display:grid;gap:2px;min-width:0;font-size:13px}
    .entitlement-main span{color:var(--aba-color-text-secondary,#475569)}
    .entitlement-period{display:grid;gap:4px;font-size:12px;font-weight:700;color:var(--aba-color-text-secondary,#475569)}
    .entitlement-actions{display:flex;gap:8px}
    @media(max-width:600px){.entitlement-row{grid-template-columns:minmax(0,1fr)}.entitlement-actions{flex-wrap:wrap}}
    .trip-filters{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:12px}
    .trip-filters label{display:grid;gap:5px;font-size:12px;font-weight:700;color:var(--aba-color-text-muted,#334155)}
    .partial-pay-form{display:flex;align-items:end;gap:10px;flex-wrap:wrap;margin-top:14px}
    .partial-pay-form label{display:grid;gap:5px;font-size:12px;font-weight:700;color:var(--aba-color-text-muted,#334155);min-width:180px;flex:1}
    .partial-pay-form .field-hint{flex-basis:100%;font-size:11px;line-height:1.6;color:var(--aba-color-text-tertiary,#6b7280);margin:0}
    .employee-row,.payroll-row{grid-template-columns:36px minmax(0,1fr) auto;align-items:center;gap:12px;min-width:0}
    .employee-mark{display:grid;place-items:center;width:36px;height:36px;background:var(--aba-color-info-soft,#e0f2fe);color:var(--aba-color-info-text,#075985);border-radius:11px;font-weight:800}
    .money-mark{background:var(--aba-color-success-soft,#dcfce7);color:var(--aba-color-success-text,#166534)}
    .actions{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:6px;min-width:0}
    .actions button{min-height:var(--aba-control-height,44px);padding:7px 10px;font-size:12px}
    .status{display:inline-flex;margin-top:5px;padding:4px 8px;border-radius:999px;background:var(--aba-color-success-soft,#dcfce7);color:var(--aba-color-success-text,#166534);font-size:11px;font-weight:700}
    .status.inactive{background:var(--aba-color-surface-hover,#f1f5f9);color:var(--aba-color-text-muted,#475569)}
    @media(max-width:600px){.section-head{display:grid;grid-template-columns:minmax(0,1fr);gap:8px}.section-head .count{justify-self:start}}
    @media(max-width:760px){
      .employee-panel{padding:15px;border-radius:13px}
      .mobile-hr-nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:5px;margin:0 0 16px;padding:5px;border:1px solid var(--aba-color-border,#e5eaf1);border-radius:13px;background:var(--aba-color-surface-subtle,#f8fafc)}
      .mobile-hr-nav button{min-width:0;min-height:48px;padding:8px 5px;border:1px solid transparent;border-radius:9px;background:transparent;color:var(--aba-color-text-secondary,#475569);font-size:12px;font-weight:800;line-height:1.35;overflow-wrap:normal}
      .mobile-hr-nav button.active{border-color:var(--aba-color-primary-border,#99f6e4);background:var(--aba-color-primary-soft,#ecfdf5);color:var(--aba-color-primary-strong,#115e59)}
      .mobile-hr-nav button:focus-visible,.employee-form-toggle:focus-visible{outline:3px solid var(--aba-color-focus-ring,#2563eb);outline-offset:2px}
      .employee-form-shell{min-width:0;margin-bottom:14px;padding:10px;border:1px solid var(--aba-color-border-subtle,#e2e8f0);border-radius:12px;background:var(--aba-color-surface-subtle,#f8fafc)}
      .employee-form-toggle{display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;min-height:48px;padding:10px 12px;border:1px solid var(--aba-color-border,#e5eaf1);border-radius:10px;background:var(--aba-color-surface,#fff);color:var(--aba-color-text-primary,#172033);font-size:13px;font-weight:800;text-align:start}
      .employee-form-toggle span:last-child{display:grid;flex:0 0 26px;width:26px;height:26px;place-items:center;border-radius:8px;background:var(--aba-color-primary-soft,#ecfdf5);color:var(--aba-color-primary-strong,#115e59);font-size:19px}
      .employee-form{display:none;margin:12px 0 2px}
      .employee-panel .employee-form-shell:not(.is-open) .employee-form{display:none}
      .employee-form-shell.is-open .employee-form{display:grid}
      .employee-panel[data-mobile-section="employees"] [data-mobile-pane="prepare"],
      .employee-panel[data-mobile-section="employees"] [data-mobile-pane="history"],
      .employee-panel[data-mobile-section="prepare"] [data-mobile-pane="employees"],
      .employee-panel[data-mobile-section="prepare"] [data-mobile-pane="history"],
      .employee-panel[data-mobile-section="history"] [data-mobile-pane="employees"],
      .employee-panel[data-mobile-section="history"] [data-mobile-pane="prepare"],
      .employee-panel[data-mobile-section="employees"] [data-mobile-pane="hr"],
      .employee-panel[data-mobile-section="prepare"] [data-mobile-pane="hr"],
      .employee-panel[data-mobile-section="history"] [data-mobile-pane="hr"],
      .employee-panel[data-mobile-section="hr"] [data-mobile-pane="employees"],
      .employee-panel[data-mobile-section="hr"] [data-mobile-pane="prepare"],
      .employee-panel[data-mobile-section="hr"] [data-mobile-pane="history"]{display:none}
      .mobile-hr-nav.with-hr{grid-template-columns:repeat(4,minmax(0,1fr))}
      .employee-row .actions,.payroll-row .actions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;justify-content:stretch}
      .employee-row .actions button,.payroll-row .actions button{min-width:0;min-height:44px;padding:8px 9px;white-space:normal;overflow-wrap:normal}
      .employee-row .actions button:nth-child(3){grid-column:1/-1}
      .section-head{align-items:flex-start}
      .notice{align-items:flex-start;flex-direction:column}
      .list-row{grid-template-columns:32px minmax(0,1fr);align-items:start}
      .employee-tools,.payroll-history-filter{grid-template-columns:minmax(0,1fr)}
      .employee-tools .count{justify-self:start}
      .employee-form,.payroll-form{grid-template-columns:minmax(0,1fr)}
      .employee-row,.payroll-row{grid-template-columns:32px minmax(0,1fr);align-items:start}
      .actions{grid-column:1/-1;justify-content:stretch}
      .actions button{flex:1;min-width:0}
    }
  `]
})
export class EmployeePayrollComponent implements OnChanges {
  @Input({ required: true }) businessId = '';
  @Input({ required: true }) currencyCode = 'EGP';
  @Input() language: 'ar' | 'en' = 'ar';
  @Output() payrollPaid = new EventEmitter<void>();

  @ViewChild('employeeFormToggle') private employeeFormToggle?: ElementRef<HTMLButtonElement>;
  @ViewChild('prepareHeading') private prepareHeading?: ElementRef<HTMLHeadingElement>;
  @ViewChild('historyHeading') private historyHeading?: ElementRef<HTMLHeadingElement>;

  employees: EmployeeRecord[] = [];
  payrollRecords: EmployeePayrollRecord[] = [];
  selectedPayroll: EmployeePayrollRecord | null = null;
  busy = false;
  error = '';
  message = '';
  employeeSearch = '';
  // 3A-920 step 1: the driver tag + list filter render only while the
  // transport switch is on (DEFAULT OFF — no tag, no chip, no column).
  transportEnabled = false;
  // 3A-920 (manager ruling 2026-11-27): the daily-wage divisor is a
  // company setting (default 30) — the hint divides by the company's
  // own count, mirroring the backend read at payroll creation.
  dailyDivisor = DEFAULT_DAILY_DIVISOR;
  driversOnly = false;
  // 3A-920 step 4: proposed driver entitlements from issued invoices —
  // confirming creates an ordinary draft payroll record; nothing is
  // ever posted automatically.
  entitlements: TransportEntitlement[] = [];
  entitlementPeriods: Record<string, string> = {};
  // 3A-920 step 5: the partial-payment amount in the payslip view,
  // prefilled with the remainder due.
  partialPayAmount = '';
  // 3A-920 step 6: the trips table of the driver being edited.
  driverTrips: DriverTripRow[] = [];
  driverTripsEmployeeId: string | null = null;
  tripFrom = '';
  tripTo = '';
  mobileSection: 'employees' | 'prepare' | 'history' | 'hr' = 'employees';
  // C7 (3A-257): the HR pane renders only while the hr feature is
  // enabled for the business (general resolver, DEFAULT OFF) — while
  // off, nothing HR-shaped exists in this workspace at all.
  hrEnabled = false;
  hrShift: HrShift | null = null;
  hrShiftStart = '09:00';
  hrShiftEnd = '17:00';
  hrQrPath = '';
  hrAttendance: HrAttendanceRecord[] = [];
  hrLeaveRequests: HrLeaveRequest[] = [];
  hrBalances: HrLeaveBalance[] = [];
  hrAbsenceSummary: HrAbsenceSummary | null = null;
  hrAbsenceEmployeeId = '';
  hrAbsenceDate = '';
  hrLeaveEmployeeId = '';
  hrLeaveType = 'annual';
  hrLeaveStart = '';
  hrLeaveEnd = '';
  // T51 (3A-260): after a four-eyes 409 on the creator's own record,
  // the sole-owner exception asks for this explicit second
  // confirmation before the approve call is retried with it.
  selfApprovalCandidate: EmployeePayrollRecord | null = null;
  employeeFormOpen = false;
  editingEmployeeId: string | null = null;
  employeeName = '';
  employeeCode = '';
  employeeEmail = '';
  employeePhone = '';
  employeeDepartment = '';
  employeeJobTitle = '';
  employeeIsDriver = false;
  // 3A-920 step 2: the wage basis + the per-trip wage. Monthly is the
  // default and today's behavior; the per-trip option only exists while
  // the transport switch is on.
  employeeWageBasis = 'monthly';
  employeeTripWage = '';
  employeeMonthlySalary = '';
  payrollEmployeeId = '';
  payrollPeriod = this.currentPeriod();
  payrollTrips = '';
  payrollWorkDays = '';
  payrollFilterPeriod = '';
  payrollAllowances = '0.00';
  payrollBonuses = '0.00';
  payrollDeductions = '0.00';
  editingPayrollId: string | null = null;
  operationId = '';
  private loadSequence = 0;

  constructor(private readonly api: ApiService, private readonly localization: LocalizationService) {}

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['businessId'] && this.businessId) {
      // Clear every workspace-scoped salary value before loading the next workspace.
      this.loadSequence++;
      this.employees = [];
      this.payrollRecords = [];
      this.clearEmployeeForm();
      this.cancelPayrollEdit();
      this.employeeSearch = '';
      this.driversOnly = false;
      this.entitlements = [];
      this.entitlementPeriods = {};
      this.transportEnabled = false;
      this.dailyDivisor = DEFAULT_DAILY_DIVISOR;
      this.hrEnabled = false;
      this.hrShift = null;
      this.hrQrPath = '';
      this.hrAttendance = [];
      this.hrLeaveRequests = [];
      this.hrBalances = [];
      this.hrAbsenceSummary = null;
      this.selfApprovalCandidate = null;
      this.mobileSection = 'employees';
      this.employeeFormOpen = false;
      this.payrollEmployeeId = '';
      this.payrollFilterPeriod = '';
      this.payrollPeriod = this.currentPeriod();
      this.operationId = '';
      this.busy = false;
      this.error = '';
      this.message = '';
      void this.loadEmployeesAndPayroll();
    }
  }

  t(key: string, params?: Record<string, string | number>): string {
    return this.localization.translate(key, params);
  }

  private focusAfterViewChange(target: 'employee-toggle' | 'prepare' | 'history'): void {
    setTimeout(() => {
      const element = target === 'employee-toggle'
        ? this.employeeFormToggle?.nativeElement
        : target === 'prepare'
          ? this.prepareHeading?.nativeElement
          : this.historyHeading?.nativeElement;
      if (element?.isConnected && element.getClientRects().length > 0) element.focus();
    }, 0);
  }

  private currentPeriod(): string {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  }

  get employeeSalaryValid(): boolean {
    const salary = Number(String(this.employeeMonthlySalary ?? '').trim());
    return Number.isFinite(salary) && salary > 0;
  }

  get employeeWageValid(): boolean {
    if (this.employeeWageBasis !== 'per_trip') return true;
    const wage = Number(String(this.employeeTripWage ?? '').trim());
    return Number.isFinite(wage) && wage > 0;
  }

  get selectedPayrollEmployee(): EmployeeRecord | undefined {
    return this.employees.find(employee => employee.id === this.payrollEmployeeId);
  }

  dailyWageOf(employee: EmployeeRecord): string {
    return (Number(employee.monthly_salary) / this.dailyDivisor).toFixed(2);
  }

  get filteredEmployees(): EmployeeRecord[] {
    const query = this.employeeSearch.trim().normalize('NFKC').toLocaleLowerCase(this.localization.locale);
    let rows = this.employees;
    if (this.driversOnly) rows = rows.filter(employee => employee.is_driver);
    if (!query) return rows;
    return rows.filter(employee =>
      [employee.name, employee.employee_code, employee.email, employee.department, employee.job_title]
        .some(value => (value || '').normalize('NFKC').toLocaleLowerCase(this.localization.locale).includes(query))
    );
  }

  setMobileSection(section: 'employees' | 'prepare' | 'history' | 'hr'): void {
    this.mobileSection = section;
  }

  toggleEmployeeForm(): void {
    this.employeeFormOpen = !this.employeeFormOpen;
  }



  formatPayrollPayoutDate(value: string | null | undefined): string {
    if (!value || !Number.isFinite(Date.parse(value))) return '—';
    return this.localization.formatDate(value, { dateStyle: 'medium' });
  }

  get employeeTableColumns(): readonly AbaRecordTableColumn[] { return [
    {key:'name',label:this.t('ui.m_18mgrmo'),primary:true},
    {key:'code',label:this.t('ui.m_13ed6g7')},
    {key:'department',label:this.t('ui.m_fcawum')},
    {key:'jobTitle',label:this.t('ui.m_qfhcd5')},
    ...(this.transportEnabled ? [{key:'driver',label:this.t('ui.employees.transport.driverTag'),kind:'status'} as const] : []),
    {key:'contact',label:this.t('ui.m_oj3j6c')},
    {key:'status',label:this.t('ui.m_jnmvwl'),kind:'status'},
  ]; }
  get employeeTableRows(): readonly AbaRecordTableRow[] { return this.filteredEmployees.map(employee=>({id:employee.id,cells:{
    name:employee.name,code:employee.employee_code||'—',department:employee.department||'—',
    jobTitle:employee.job_title||'—',driver:employee.is_driver?this.t('ui.employees.transport.driverTag'):'',
    contact:[employee.email,employee.phone].filter(Boolean).join(' · ')||'—',
    status:employee.is_active?this.t('ui.m_sjpv56'):this.t('ui.m_1200s7g'),
  },actions:[
    {id:'edit',label:this.t('ui.m_s21yyp'),disabled:this.busy},
    {id:'prepare',label:this.t('ui.m_1dxu3h'),disabled:this.busy||!employee.is_active},
    {id:'toggle',label:employee.is_active?this.t('ui.m_1m2o7qm'):this.t('ui.m_nu199a'),disabled:this.busy},
  ]})); }
  get payrollTableColumns(): readonly AbaRecordTableColumn[] { return [
    {key:'employee',label:this.t('ui.m_18mgrmo'),primary:true},
    {key:'period',label:this.t('ui.m_ziwhp0')},
    {key:'base',label:this.t('ui.m_7go201'),kind:'numeric'},
    {key:'additions',label:this.t('ui.m_s8dmdz'),kind:'numeric'},
    {key:'deductions',label:this.t('ui.m_oxttnb'),kind:'numeric'},
    {key:'net',label:this.t('ui.m_rym52c'),kind:'numeric'},
    {key:'status',label:this.t('ui.m_jnmvwl'),kind:'status'},
    {key:'payout',label:this.t('ui.m_y96e6r')},
  ]; }
  get payrollTableRows(): readonly AbaRecordTableRow[] { return this.payrollRecords.map(payroll=>({id:payroll.id,cells:{
    employee:payroll.employee_name,period:payroll.period,base:`${payroll.base_salary}\u00A0${this.currencyCode}`,
    additions:`${payroll.allowances} + ${payroll.bonuses}\u00A0${this.currencyCode}`,
    deductions:`${payroll.deductions}\u00A0${this.currencyCode}`,net:`${payroll.net_pay}\u00A0${this.currencyCode}`,
    status:this.payrollStatusLabel(payroll.status),payout:this.formatPayrollPayoutDate(payroll.paid_at),
  },actions:[
    {id:'view',label:this.t('app.payslip.title')},
    ...(payroll.status==='draft'?[
      {id:'edit',label:this.t('ui.m_s0gv7p'),disabled:this.busy||!!this.operationId},
      {id:'approve',label:this.t('ui.m_1fxt7vn'),disabled:this.busy||!!this.operationId},
    ]:payroll.status==='approved'?[
      {id:'pay',label:this.t('ui.m_6uxmtn'),disabled:this.busy||!!this.operationId},
    ]:[]),
  ]})); }
  onEmployeeRecordAction(action:AbaRecordTableActionEvent):void {
    const employee=this.filteredEmployees.find(item=>item.id===action.rowId); if(!employee)return;
    if(action.actionId==='edit')this.editEmployee(employee);
    else if(action.actionId==='prepare')this.preparePayroll(employee);
    else if(action.actionId==='toggle')void this.toggleEmployeeActive(employee);
  }
  onPayrollRecordAction(action:AbaRecordTableActionEvent):void {
    const payroll=this.payrollRecords.find(item=>item.id===action.rowId); if(!payroll)return;
    // 3A-699 (U12): the payslip is a read-only view of the record — it stays
    // available while an operation runs and never mutates payroll state.
    if(action.actionId==='view'){ this.selectedPayroll = payroll; this.partialPayAmount = payroll.remaining_amount ?? payroll.net_pay; return; }
    if(this.busy||this.operationId)return;
    if(action.actionId==='edit'&&payroll.status==='draft')this.editPayroll(payroll);
    else if(action.actionId==='approve'&&payroll.status==='draft')void this.approvePayroll(payroll);
    else if(action.actionId==='pay'&&payroll.status==='approved')void this.payPayroll(payroll);
  }

  clearPayrollPeriodFilter(): void {
    if (!this.payrollFilterPeriod) return;
    this.payrollFilterPeriod = '';
    void this.loadEmployeesAndPayroll();
  }

  payrollStatusLabel(status: EmployeePayrollRecord['status']): string {
    const keys: Record<EmployeePayrollRecord['status'], string> = {
      draft: 'app.payrollStatus.draft',
      approved: 'app.payrollStatus.approved',
      paid: 'app.payrollStatus.paid',
    };
    return this.t(keys[status]);
  }

  async loadEmployeesAndPayroll(): Promise<void> {
    if (!this.businessId) return;
    const businessId = this.businessId;
    const sequence = ++this.loadSequence;
    this.busy = true;
    this.error = '';
    try {
      const [employees, payrollRecords, settings, featureStates] = await Promise.all([
        this.api.employees(businessId),
        this.api.payroll(businessId, this.payrollFilterPeriod || undefined),
        this.api.listSettings(businessId),
        this.api.features(businessId),
      ]);
      if (sequence !== this.loadSequence || this.businessId !== businessId) return;
      this.employees = employees;
      this.payrollRecords = payrollRecords;
      // 3A-920: the transport switch rides the same load — one extra
      // read, no new endpoint.
      this.transportEnabled = transportEnabledFromSettings(settings);
      this.dailyDivisor = dailyDivisorFromSettings(settings);
      // C7 + D7: the HR display decision comes from the resolved
      // feature states (GET .../features), not from the stored
      // settings row — the resolver (tier default + override +
      // kill switch) is the single source of truth. While off the
      // pane is not rendered and no HR endpoint is called.
      this.hrEnabled = featureStates.features.hr.enabled;
      if (this.hrEnabled) {
        await this.loadHr(businessId);
        if (sequence !== this.loadSequence || this.businessId !== businessId) return;
      }
      // 3A-920 step 4: the proposed-entitlement queue loads only while
      // the switch is on; while off, stored proposals wait untouched.
      this.entitlements = this.transportEnabled ? await this.api.transportEntitlements(businessId) : [];
      if (sequence !== this.loadSequence || this.businessId !== businessId) return;
      for (const item of this.entitlements) {
        if (!this.entitlementPeriods[item.invoice_id]) {
          this.entitlementPeriods[item.invoice_id] = item.issue_date ? item.issue_date.slice(0, 7) : this.currentPeriod();
        }
      }
      if (!this.employees.some(item => item.id === this.payrollEmployeeId && item.is_active)) {
        this.payrollEmployeeId = this.employees.find(item => item.is_active)?.id || '';
      }
    } catch (error) {
      if (sequence === this.loadSequence && this.businessId === businessId) this.error = this.errorMessage(error);
    } finally {
      if (sequence === this.loadSequence && this.businessId === businessId) this.busy = false;
    }
  }

  /** 3A-920 step 4: confirm a proposal into an ordinary DRAFT payroll record. */
  async confirmEntitlement(item: TransportEntitlement): Promise<void> {
    if (!this.businessId || this.busy) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      const period = this.entitlementPeriods[item.invoice_id] || undefined;
      await this.api.confirmTransportEntitlement(this.businessId, item.invoice_id, period);
      this.message = this.t('ui.employees.transportEntitlements.confirmed');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      this.error = this.errorMessage(error);
      this.busy = false;
    }
  }

  /** 3A-920 step 4: dismiss a proposal — the invoice keeps its block data. */
  async dismissEntitlement(item: TransportEntitlement): Promise<void> {
    if (!this.businessId || this.busy) return;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      await this.api.dismissTransportEntitlement(this.businessId, item.invoice_id);
      this.message = this.t('ui.employees.transportEntitlements.dismissed');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      this.error = this.errorMessage(error);
      this.busy = false;
    }
  }

  private errorMessage(error: unknown): string {
    return error instanceof Error ? error.message : this.t('ui.m_1ks1z7m');
  }

  private clearEmployeeForm(): void {
    this.editingEmployeeId = null;
    this.employeeName = '';
    this.employeeCode = '';
    this.employeeEmail = '';
    this.employeePhone = '';
    this.employeeDepartment = '';
    this.employeeJobTitle = '';
    this.employeeIsDriver = false;
    this.employeeWageBasis = 'monthly';
    this.employeeTripWage = '';
    this.employeeMonthlySalary = '';
    this.driverTrips = [];
    this.driverTripsEmployeeId = null;
    this.tripFrom = '';
    this.tripTo = '';
  }

  editEmployee(employee: EmployeeRecord): void {
    this.mobileSection = 'employees';
    this.employeeFormOpen = true;
    this.editingEmployeeId = employee.id;
    this.employeeName = employee.name;
    this.employeeCode = employee.employee_code || '';
    this.employeeEmail = employee.email || '';
    this.employeePhone = employee.phone || '';
    this.employeeDepartment = employee.department || '';
    this.employeeJobTitle = employee.job_title || '';
    this.employeeIsDriver = employee.is_driver;
    this.employeeWageBasis = employee.wage_basis;
    this.employeeTripWage = employee.trip_wage ?? '';
    this.employeeMonthlySalary = employee.monthly_salary;
    this.message = '';
    this.error = '';
    // 3A-920 step 6: a driver's profile carries their trips table.
    this.driverTrips = [];
    this.driverTripsEmployeeId = null;
    this.tripFrom = '';
    this.tripTo = '';
    if (this.transportEnabled && employee.is_driver) {
      this.driverTripsEmployeeId = employee.id;
      void this.loadDriverTrips(employee.id);
    }
  }

  async loadDriverTrips(employeeId: string): Promise<void> {
    const businessId = this.businessId;
    try {
      const rows = await this.api.driverTrips(businessId, employeeId);
      if (this.businessId === businessId && this.driverTripsEmployeeId === employeeId) {
        this.driverTrips = rows;
      }
    } catch {
      if (this.businessId === businessId && this.driverTripsEmployeeId === employeeId) {
        this.driverTrips = [];
      }
    }
  }

  get filteredDriverTrips(): DriverTripRow[] {
    return this.driverTrips.filter((row) => {
      const day = (row.issue_date ?? '').slice(0, 10);
      if (this.tripFrom && day < this.tripFrom) return false;
      if (this.tripTo && day > this.tripTo) return false;
      return true;
    });
  }

  driverTripStatusLabel(row: DriverTripRow): string {
    if (row.entitlement_status === 'proposed') return this.t('ui.invoices.transport.statusProposed');
    if (row.entitlement_status === 'dismissed') return this.t('ui.invoices.transport.statusDismissed');
    if (row.entitlement_status === 'cancelled') return this.t('ui.invoices.transport.statusCancelled');
    const due = Number(row.due ?? '0');
    const paid = Number(row.paid ?? '0');
    if (due > 0 && paid >= due) return this.t('ui.employees.driverTrips.fullyPaid');
    if (paid > 0) return this.t('ui.employees.driverTrips.partiallyPaid');
    return this.t('ui.invoices.transport.statusConfirmed');
  }

  cancelEmployeeEdit(): void {
    this.clearEmployeeForm();
    this.employeeFormOpen = false;
    this.focusAfterViewChange('employee-toggle');
  }

  async saveEmployee(): Promise<void> {
    const name = this.employeeName.trim();
    const monthlySalary = String(this.employeeMonthlySalary ?? '').trim();
    if (!this.businessId || !name || !this.employeeSalaryValid || !this.employeeWageValid) {
      this.error = this.t('ui.m_1cpyz98');
      return;
    }
    const businessId = this.businessId;
    const employeeId = this.editingEmployeeId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      if (employeeId) {
        await this.api.updateEmployee(businessId, employeeId, {
          name,
          employee_code: this.employeeCode.trim() || null,
          email: this.employeeEmail.trim() || null,
          phone: this.employeePhone.trim() || null,
          department: this.employeeDepartment.trim() || null,
          job_title: this.employeeJobTitle.trim() || null,
          is_driver: this.employeeIsDriver,
          wage_basis: this.employeeWageBasis,
          // The trip wage is only sent while the basis is per-trip — a
          // stored wage stays stored (hidden, never deleted) otherwise.
          ...(this.employeeWageBasis === 'per_trip' ? {trip_wage: this.employeeTripWage.trim() || null} : {}),
          monthly_salary: monthlySalary
        });
      } else {
        await this.api.createEmployee(businessId, {
          name,
          employee_code: this.employeeCode.trim() || undefined,
          email: this.employeeEmail.trim() || undefined,
          phone: this.employeePhone.trim() || undefined,
          department: this.employeeDepartment.trim() || undefined,
          job_title: this.employeeJobTitle.trim() || undefined,
          is_driver: this.employeeIsDriver,
          wage_basis: this.employeeWageBasis,
          ...(this.employeeWageBasis === 'per_trip' ? {trip_wage: this.employeeTripWage.trim() || undefined} : {}),
          monthly_salary: monthlySalary
        });
      }
      if (this.businessId !== businessId) return;
      this.clearEmployeeForm();
      this.employeeFormOpen = false;
      this.focusAfterViewChange('employee-toggle');
      this.message = this.t('ui.m_1b25esl');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
    } finally {
      if (this.businessId === businessId) this.busy = false;
    }
  }

  async toggleEmployeeActive(employee: EmployeeRecord): Promise<void> {
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      await this.api.updateEmployee(businessId, employee.id, { is_active: !employee.is_active });
      if (this.businessId !== businessId) return;
      this.message = employee.is_active
        ? this.t('ui.m_16aif5r')
        : this.t('ui.m_snw5ss');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
    } finally {
      if (this.businessId === businessId) this.busy = false;
    }
  }

  preparePayroll(employee: EmployeeRecord): void {
    if (!employee.is_active) return;
    this.mobileSection = 'prepare';
    this.focusAfterViewChange('prepare');
    this.payrollEmployeeId = employee.id;
    this.editingPayrollId = null;
    this.payrollPeriod = this.currentPeriod();
    this.payrollTrips = '';
    this.payrollWorkDays = '';
    this.payrollAllowances = '0.00';
    this.payrollBonuses = '0.00';
    this.payrollDeductions = '0.00';
    this.message = this.t('ui.m_8iugq2');
    this.error = '';
  }

  editPayroll(record: EmployeePayrollRecord): void {
    if (record.status !== 'draft') return;
    this.mobileSection = 'prepare';
    this.focusAfterViewChange('prepare');
    this.editingPayrollId = record.id;
    this.payrollEmployeeId = record.employee_id;
    this.payrollPeriod = record.period;
    this.payrollAllowances = record.allowances;
    this.payrollBonuses = record.bonuses;
    this.payrollDeductions = record.deductions;
    this.message = this.t('ui.m_tvicvv');
    this.error = '';
  }

  cancelPayrollEdit(): void {
    this.editingPayrollId = null;
    this.payrollTrips = '';
    this.payrollWorkDays = '';
    this.payrollAllowances = '0.00';
    this.payrollBonuses = '0.00';
    this.payrollDeductions = '0.00';
  }

  async savePayroll(): Promise<void> {
    if (!this.businessId || !this.payrollEmployeeId) return;
    if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(this.payrollPeriod)) {
      this.error = this.t('ui.m_5phvdg');
      return;
    }
    const amounts = [this.payrollAllowances, this.payrollBonuses, this.payrollDeductions]
      .map(value => Number(String(value ?? '').trim()));
    if (amounts.some(value => !Number.isFinite(value) || value < 0)) {
      this.error = this.t('ui.m_18po2rz');
      return;
    }
    // 3A-920 step 2: the units the base is computed from — required by
    // the server for the matching basis, rejected for any other basis.
    // (Editing an existing record never touches the units: they are
    // creation-time facts, so a closed period can never be recomputed.)
    const basis = this.selectedPayrollEmployee?.wage_basis;
    const trips = Number(String(this.payrollTrips ?? '').trim());
    const workDays = Number(String(this.payrollWorkDays ?? '').trim());
    if (basis === 'per_trip' && (!Number.isInteger(trips) || trips < 0)) {
      this.error = this.t('ui.m_18po2rz');
      return;
    }
    if (basis === 'daily' && (!Number.isInteger(workDays) || workDays < 0 || workDays > 31)) {
      this.error = this.t('ui.m_18po2rz');
      return;
    }
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      if (this.editingPayrollId) {
        await this.api.updatePayroll(businessId, this.editingPayrollId, {
          allowances: String(this.payrollAllowances).trim(),
          bonuses: String(this.payrollBonuses).trim(),
          deductions: String(this.payrollDeductions).trim()
        });
        this.message = this.t('ui.m_1kw9p17');
      } else {
        await this.api.createPayroll(businessId, this.payrollEmployeeId, {
          period: this.payrollPeriod,
          allowances: String(this.payrollAllowances).trim(),
          bonuses: String(this.payrollBonuses).trim(),
          deductions: String(this.payrollDeductions).trim(),
          ...(basis === 'per_trip' ? {trips} : {}),
          ...(basis === 'daily' ? {work_days: workDays} : {})
        });
        this.message = this.t('ui.m_1nhx55s');
      }
      if (this.businessId !== businessId) return;
      this.cancelPayrollEdit();
      this.mobileSection = 'history';
      this.focusAfterViewChange('history');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
    } finally {
      if (this.businessId === businessId) this.busy = false;
    }
  }

  async approvePayroll(record: EmployeePayrollRecord): Promise<void> {
    const businessId = this.businessId;
    this.operationId = record.id;
    this.error = '';
    this.message = '';
    this.selfApprovalCandidate = null;
    try {
      await this.api.approvePayroll(businessId, record.id);
      if (this.businessId !== businessId) return;
      this.message = this.t('ui.m_t0k8em');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) {
        const failure = this.errorMessage(error);
        // A timeout may occur after the transaction committed; reload to reconcile the visible status.
        await this.loadEmployeesAndPayroll();
        if (this.businessId !== businessId) return;
        if (failure.includes('different owner')) {
          // T51: the creator hit four-eyes. If this business has a
          // second owner the refusal is final; if the owner is the
          // ONLY owner, the exception path asks for the explicit
          // second confirmation rendered under the history table.
          this.selfApprovalCandidate = record;
        } else {
          this.error = failure;
        }
      }
    } finally {
      if (this.operationId === record.id) this.operationId = '';
    }
  }

  /** T51 (3A-260): the sole-owner exception's second step — the
   *  owner confirms, explicitly, that he is approving his OWN
   *  record; the server still verifies the business has exactly
   *  one owner and audits the self-approval. */
  async confirmSelfApproval(): Promise<void> {
    const record = this.selfApprovalCandidate;
    if (!record || !this.businessId) return;
    const businessId = this.businessId;
    this.operationId = record.id;
    this.error = '';
    this.message = '';
    try {
      await this.api.approvePayroll(businessId, record.id, { confirm_self_approval: true });
      if (this.businessId !== businessId) return;
      this.selfApprovalCandidate = null;
      this.message = this.t('hrCenter.selfApproval.done');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) {
        // A second owner exists (or another refusal): the exception
        // does not apply — surface the server's answer plainly.
        this.selfApprovalCandidate = null;
        this.error = this.errorMessage(error);
      }
    } finally {
      if (this.operationId === record.id) this.operationId = '';
    }
  }

  cancelSelfApproval(): void {
    this.selfApprovalCandidate = null;
  }

  // ------------------------------------------------------------------
  // C7 (3A-257): HR pane — shift, QR attendance, leave, balances.
  // Every call is owner-only and switch-gated server-side; these
  // methods only run while the pane is rendered (hrEnabled).
  // ------------------------------------------------------------------

  async loadHr(businessId: string): Promise<void> {
    const [shift, qr, attendance, leave, balances, absence] = await Promise.all([
      this.api.hrShift(businessId),
      this.api.hrQr(businessId),
      this.api.hrAttendance(businessId),
      this.api.hrLeave(businessId),
      this.api.hrLeaveBalances(businessId),
      this.api.hrAbsenceSummary(businessId, this.payrollFilterPeriod || this.currentPeriod()),
    ]);
    if (this.businessId !== businessId) return;
    this.hrShift = shift;
    if (shift) {
      this.hrShiftStart = shift.start_time;
      this.hrShiftEnd = shift.end_time;
    }
    this.hrQrPath = qr.path ? `${window.location.origin}${qr.path.replace('/api/v1/attendance/', '/attendance/')}` : '';
    this.hrAttendance = attendance;
    this.hrLeaveRequests = leave;
    this.hrBalances = balances;
    this.hrAbsenceSummary = absence;
    if (!this.hrAbsenceEmployeeId) this.hrAbsenceEmployeeId = this.employees.find(item => item.is_active)?.id || '';
    if (!this.hrLeaveEmployeeId) this.hrLeaveEmployeeId = this.employees.find(item => item.is_active)?.id || '';
  }

  async saveHrShift(): Promise<void> {
    if (!this.businessId || this.busy) return;
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      this.hrShift = await this.api.updateHrShift(businessId, {
        start_time: this.hrShiftStart, end_time: this.hrShiftEnd,
      });
      if (this.businessId !== businessId) return;
      this.message = this.t('hrCenter.shift.saved');
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
    } finally {
      if (this.businessId === businessId) this.busy = false;
    }
  }

  async regenerateHrQr(): Promise<void> {
    if (!this.businessId || this.busy) return;
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      const qr = await this.api.regenerateHrQr(businessId);
      if (this.businessId !== businessId) return;
      this.hrQrPath = qr.path ? `${window.location.origin}${qr.path.replace('/api/v1/attendance/', '/attendance/')}` : '';
      this.message = this.t('hrCenter.qr.regenerated');
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
    } finally {
      if (this.businessId === businessId) this.busy = false;
    }
  }

  hrAttendanceStatusLabel(status: HrAttendanceRecord['status']): string {
    return this.t(`hrCenter.attendance.status.${status}`);
  }

  hrLeaveTypeLabel(type: HrLeaveRequest['leave_type']): string {
    return this.t(`hrCenter.leave.type.${type}`);
  }

  hrLeaveStatusLabel(status: HrLeaveRequest['status']): string {
    return this.t(`hrCenter.leave.status.${status}`);
  }

  get hrPendingAttendance(): HrAttendanceRecord[] {
    return this.hrAttendance.filter(record => record.status === 'pending');
  }

  get hrPendingLeave(): HrLeaveRequest[] {
    return this.hrLeaveRequests.filter(request => request.status === 'pending');
  }

  async decideHrAttendance(record: HrAttendanceRecord, decision: 'approve' | 'reject'): Promise<void> {
    if (!this.businessId || this.busy) return;
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      if (decision === 'approve') await this.api.approveHrAttendance(businessId, record.id);
      else await this.api.rejectHrAttendance(businessId, record.id);
      if (this.businessId !== businessId) return;
      this.message = this.t(decision === 'approve' ? 'hrCenter.attendance.approved' : 'hrCenter.attendance.rejected');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
      this.busy = false;
    }
  }

  async recordHrAbsence(): Promise<void> {
    if (!this.businessId || this.busy || !this.hrAbsenceEmployeeId || !this.hrAbsenceDate) return;
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      await this.api.recordHrAbsence(businessId, {
        employee_id: this.hrAbsenceEmployeeId, date: this.hrAbsenceDate,
      });
      if (this.businessId !== businessId) return;
      this.message = this.t('hrCenter.absence.recorded');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
      this.busy = false;
    }
  }

  async createHrLeave(): Promise<void> {
    if (!this.businessId || this.busy || !this.hrLeaveEmployeeId || !this.hrLeaveStart || !this.hrLeaveEnd) return;
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      await this.api.createHrLeave(businessId, {
        employee_id: this.hrLeaveEmployeeId, leave_type: this.hrLeaveType,
        start_date: this.hrLeaveStart, end_date: this.hrLeaveEnd,
      });
      if (this.businessId !== businessId) return;
      this.message = this.t('hrCenter.leave.recorded');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
      this.busy = false;
    }
  }

  async decideHrLeave(request: HrLeaveRequest, decision: 'approve' | 'reject'): Promise<void> {
    if (!this.businessId || this.busy) return;
    const businessId = this.businessId;
    this.busy = true;
    this.error = '';
    this.message = '';
    try {
      if (decision === 'approve') await this.api.approveHrLeave(businessId, request.id);
      else await this.api.rejectHrLeave(businessId, request.id);
      if (this.businessId !== businessId) return;
      this.message = this.t(decision === 'approve' ? 'hrCenter.leave.approved' : 'hrCenter.leave.rejected');
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) this.error = this.errorMessage(error);
      this.busy = false;
    }
  }

  // 3A-920 step 5: record one partial payment; the remainder stays
  // due and the record flips to paid only when the payments sum
  // reaches the net (decided server-side).
  async payPart(record: EmployeePayrollRecord): Promise<void> {
    const businessId = this.businessId;
    const amount = this.partialPayAmount.trim();
    if (!amount || this.busy) return;
    this.operationId = record.id;
    this.error = '';
    this.message = '';
    try {
      const updated = await this.api.recordPayrollPayment(businessId, record.id, amount);
      if (this.businessId !== businessId) return;
      this.message = this.t(
        updated.status === 'paid'
          ? 'ui.employees.partialPayment.completed'
          : 'ui.employees.partialPayment.recorded'
      );
      this.payrollPaid.emit();
      await this.loadEmployeesAndPayroll();
      if (this.businessId === businessId) {
        const fresh = this.payrollRecords.find((item) => item.id === record.id) ?? null;
        this.selectedPayroll = fresh;
        this.partialPayAmount = fresh ? (fresh.remaining_amount ?? fresh.net_pay) : '';
      }
    } catch (error) {
      if (this.businessId === businessId) {
        const failure = this.errorMessage(error);
        await this.loadEmployeesAndPayroll();
        if (this.businessId === businessId) this.error = failure;
      }
    } finally {
      if (this.operationId === record.id) this.operationId = '';
    }
  }

  async payPayroll(record: EmployeePayrollRecord): Promise<void> {
    const businessId = this.businessId;
    this.operationId = record.id;
    this.error = '';
    this.message = '';
    try {
      // Wave A GUARD-006: the pay call carries the record's period
      // as its typed confirmation (GUARD-004) — the period is
      // validated through the shared guard before the API call, so a
      // record with no period never sends a doomed request.
      requireNonBlank(record.period, 'Payroll period');
      await this.api.payPayroll(businessId, record.id, record.period);
      if (this.businessId !== businessId) return;
      this.message = this.t('ui.m_i4zbum');
      this.payrollPaid.emit();
      await this.loadEmployeesAndPayroll();
    } catch (error) {
      if (this.businessId === businessId) {
        const failure = this.errorMessage(error);
        // A lost response must not make the UI imply that the payment did not happen.
        await this.loadEmployeesAndPayroll();
        if (this.businessId === businessId) this.error = failure;
      }
    } finally {
      if (this.operationId === record.id) this.operationId = '';
    }
  }
}
