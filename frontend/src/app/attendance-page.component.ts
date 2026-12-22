import { CommonModule } from '@angular/common';
import { Component, Input, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, AttendancePageData } from './api.service';
import { LocalizationService } from './localization.service';

/**
 * C7 (3A-257, decision 4): the public QR attendance page.
 *
 * An employee scans the business's QR code and lands here — no
 * login exists for employees (they are records, separate from
 * memberships), so the unguessable per-business token in the URL
 * is the whole capability. The page shows only the business name,
 * today's date, the fixed shift and the active employees' names;
 * a check-in lands PENDING for the owner's approval, and a leave
 * request lands pending the same way. An unknown / rotated /
 * switched-off link renders the designed invalid state — never a
 * raw error.
 */
@Component({
  selector: 'aba-attendance-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <main class="attendance-page" [attr.lang]="language" [attr.dir]="language === 'ar' ? 'rtl' : 'ltr'">
      @if (loading) {
        <section class="card"><p class="muted">{{ t('hrCenter.page.loading') }}</p></section>
      } @else if (invalidLink) {
        <section class="card">
          <h1>{{ t('hrCenter.page.invalidTitle') }}</h1>
          <p class="muted">{{ t('hrCenter.page.invalidBody') }}</p>
        </section>
      } @else if (loadError) {
        <section class="card">
          <h1>{{ t('hrCenter.page.errorTitle') }}</h1>
          <p class="muted">{{ loadError }}</p>
          <button class="primary" type="button" (click)="load()">{{ t('hrCenter.page.retry') }}</button>
        </section>
      } @else if (page) {
        <section class="card">
          <h1><bdi>{{ page.business_name }}</bdi></h1>
          <p class="muted"><bdi dir="ltr">{{ page.date }}</bdi>@if (page.shift) { · {{ t('hrCenter.page.shift') }} <bdi dir="ltr">{{ page.shift.start_time }} – {{ page.shift.end_time }}</bdi> }</p>

          @if (notice) { <p class="notice" role="status">{{ notice }}</p> }
          @if (error) { <p class="error" role="alert">{{ error }}</p> }

          <h2>{{ t('hrCenter.page.checkInTitle') }}</h2>
          <form (ngSubmit)="checkIn()">
            <label>{{ t('hrCenter.page.employee') }}
              <select name="attendanceEmployeeId" required [disabled]="busy" [(ngModel)]="employeeId">
                <option value="" disabled>{{ t('hrCenter.page.pickEmployee') }}</option>
                @for (employee of page.employees; track employee.id) {
                  <option [value]="employee.id">{{ employee.name }}</option>
                }
              </select>
            </label>
            <button class="primary wide" type="submit" [disabled]="busy || !employeeId">{{ t('hrCenter.page.checkIn') }}</button>
          </form>

          <h2>{{ t('hrCenter.page.leaveTitle') }}</h2>
          <form (ngSubmit)="requestLeave()">
            <label>{{ t('hrCenter.leave.typeLabel') }}
              <select name="attendanceLeaveType" required [disabled]="busy" [(ngModel)]="leaveType">
                <option value="annual">{{ t('hrCenter.leave.type.annual') }}</option>
                <option value="sick">{{ t('hrCenter.leave.type.sick') }}</option>
                <option value="unpaid">{{ t('hrCenter.leave.type.unpaid') }}</option>
              </select>
            </label>
            <label>{{ t('hrCenter.leave.start') }}
              <input name="attendanceLeaveStart" type="date" required [disabled]="busy" [(ngModel)]="leaveStart">
            </label>
            <label>{{ t('hrCenter.leave.end') }}
              <input name="attendanceLeaveEnd" type="date" required [disabled]="busy" [(ngModel)]="leaveEnd">
            </label>
            <button class="primary wide" type="submit" [disabled]="busy || !employeeId || !leaveStart || !leaveEnd">{{ t('hrCenter.page.leaveSubmit') }}</button>
          </form>
          <p class="muted small">{{ t('hrCenter.page.pendingHint') }}</p>
        </section>
      }
    </main>
  `,
  styles: [`
    :host{display:block;color:var(--aba-color-text-primary,#172033)}
    .attendance-page{min-height:100dvh;display:grid;place-items:start center;padding:22px 14px;background:var(--aba-color-surface-subtle,#f8fafc)}
    .card{width:100%;max-width:430px;background:var(--aba-color-surface,#fff);border:1px solid var(--aba-color-border,#e5eaf1);border-radius:14px;padding:22px}
    h1{font-size:19px;margin:0 0 8px}
    h2{font-size:14px;margin:22px 0 10px}
    form{display:grid;gap:12px}
    label{display:grid;gap:6px;font-size:12px;font-weight:700;color:var(--aba-color-text-muted,#374151)}
    input,select{width:100%;min-width:0;border:1px solid var(--aba-color-border-strong,#d1d5db);border-radius:11px;background:var(--aba-color-surface,#fff);padding:11px 12px;font-size:13px;color:var(--aba-color-text-primary,#111827)}
    .primary{border-radius:9px;padding:11px 13px;font-weight:700;font-size:13px;border:1px solid var(--aba-color-primary,#0f766e);background:var(--aba-color-primary,#0f766e);color:var(--aba-color-on-primary,#fff);cursor:pointer}
    .primary:disabled{opacity:.55;cursor:not-allowed}
    .wide{width:100%}
    .muted{font-size:12px;color:var(--aba-color-text-tertiary,#6b7280);line-height:1.7}
    .small{margin-top:16px}
    .notice{background:var(--aba-color-success-soft,#ecfdf5);border:1px solid var(--aba-color-success-border,#bbf7d0);border-radius:10px;padding:11px;font-size:12px;line-height:1.6;color:var(--aba-color-success-text,#065f46)}
    .error{color:var(--aba-color-danger-text,#991b1b);background:var(--aba-color-danger-soft,#fef2f2);border:1px solid var(--aba-color-danger-border,#fecaca);border-radius:10px;padding:11px;font-size:12px;line-height:1.6}
  `],
})
export class AttendancePageComponent implements OnInit {
  @Input({ required: true }) token = '';
  @Input() language: 'ar' | 'en' = 'ar';

  page: AttendancePageData | null = null;
  loading = true;
  invalidLink = false;
  loadError = '';
  busy = false;
  notice = '';
  error = '';
  employeeId = '';
  leaveType = 'annual';
  leaveStart = '';
  leaveEnd = '';

  constructor(private readonly api: ApiService, private readonly localization: LocalizationService) {}

  ngOnInit(): void {
    void this.load();
  }

  t(key: string, params?: Record<string, string | number>): string {
    return this.localization.translate(key, params);
  }

  async load(): Promise<void> {
    this.loading = true;
    this.invalidLink = false;
    this.loadError = '';
    try {
      this.page = await this.api.attendancePage(this.token);
    } catch (error) {
      const status = (error as { status?: number } | null)?.status;
      if (status === 404) {
        // Unknown token, rotated link, inactive business or the HR
        // switch off — one designed state for all of them.
        this.invalidLink = true;
      } else {
        this.loadError = this.t('hrCenter.page.loadFailed');
      }
    } finally {
      this.loading = false;
    }
  }

  async checkIn(): Promise<void> {
    if (this.busy || !this.employeeId) return;
    this.busy = true;
    this.error = '';
    this.notice = '';
    try {
      await this.api.attendanceCheckIn(this.token, this.employeeId);
      this.notice = this.t('hrCenter.page.checkedIn');
    } catch (error) {
      const status = (error as { status?: number } | null)?.status;
      this.error = this.t(status === 409 ? 'hrCenter.page.alreadyRegistered' : 'hrCenter.page.submitFailed');
    } finally {
      this.busy = false;
    }
  }

  async requestLeave(): Promise<void> {
    if (this.busy || !this.employeeId || !this.leaveStart || !this.leaveEnd) return;
    this.busy = true;
    this.error = '';
    this.notice = '';
    try {
      await this.api.attendanceLeaveRequest(this.token, {
        employee_id: this.employeeId, leave_type: this.leaveType,
        start_date: this.leaveStart, end_date: this.leaveEnd,
      });
      this.notice = this.t('hrCenter.page.leaveSent');
    } catch (error) {
      const status = (error as { status?: number } | null)?.status;
      this.error = this.t(status === 422 ? 'hrCenter.page.leaveInvalid' : 'hrCenter.page.submitFailed');
    } finally {
      this.busy = false;
    }
  }
}
