// 3A-255 C5 (inventory count, transfers, reorder points): the
// inventory section inside the products tab — a data-owning workspace
// component (the taxes-workspace pattern): it owns the low-stock
// signal, the count sessions, the transfers and the per-product
// reorder-point editor. Counted quantities are entered by hand; the
// variance is COMPUTED by the server (counted - system), never typed.
// Closing posts one auditable adjustment per non-zero variance. All
// quantity changes are owner-only on the server; the UI hides the
// owner actions from staff.
import { Component, inject, input, OnChanges, OnInit, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  ApiService, type LowStockItem, type Product, type StockCountSession, type StockTransfer,
} from './api.service';
import { LocalizationService } from './localization.service';
import { WorkspaceLoadGuard, runTenantScopedRequest, type TenantRequestContext } from './workspace-load-guard';
import { AbaCardComponent } from './shared/ui/aba-card.component';
import { AbaSectionHeaderComponent } from './shared/ui/aba-section-header.component';
import { AbaStateMessageComponent } from './shared/ui/aba-state-message.component';

interface CountDraft {
  counted: string;
  reason: string;
}

@Component({
  selector: 'aba-inventory-count',
  standalone: true,
  imports: [CommonModule, FormsModule, AbaCardComponent, AbaSectionHeaderComponent, AbaStateMessageComponent],
  template: `
              <section abaCard class="panel inventory-count">
                <aba-section-header [title]="t('ui.inventory.title')" [description]="t('ui.inventory.description')" />
                @if (notice) { <aba-state-message kind="success" [description]="notice" /> }
                @if (loadError) { <aba-state-message kind="error" [description]="loadError" /> }
                @if (loading && !sessions.length && !transfers.length) {
                  <p class="muted">{{ t('ui.m_1oo6dkn') }}</p>
                }
                <div class="inventory-low-stock">
                  <h3>{{ t('ui.inventory.lowStockTitle') }}</h3>
                  @if (!lowStock.length) {
                    <p class="muted">{{ t('ui.inventory.lowStockEmpty') }}</p>
                  } @else {
                    <div class="low-stock-rows">
                      @for (item of lowStock; track item.product_id) {
                        <div class="low-stock-row">
                          <strong>{{ item.name }}</strong>
                          <span>{{ t('ui.inventory.stockQuantity') }}: {{ item.stock_quantity }}</span>
                          <span>{{ t('ui.inventory.reorderPoint') }}: {{ item.reorder_point }}</span>
                          <span class="low-stock-badge" [class.out-of-stock]="item.state === 'out_of_stock'">{{ item.state === 'out_of_stock' ? t('ui.inventory.stateOutOfStock') : t('ui.inventory.stateRunningLow') }}</span>
                        </div>
                      }
                    </div>
                  }
                </div>
                @if (isOwner) {
                  <div class="inventory-reorder">
                    <h3>{{ t('ui.inventory.reorderTitle') }}</h3>
                    <p class="muted">{{ t('ui.inventory.reorderHint') }}</p>
                    <div class="reorder-form">
                      <label class="field">{{ t('ui.inventory.selectProduct') }}
                        <select name="reorderProduct" [(ngModel)]="reorderProductId" [disabled]="reorderSaving">
                          <option value="">{{ t('ui.inventory.selectProduct') }}</option>
                          @for (product of trackedProducts(); track product.id) {
                            <option [value]="product.id">{{ product.name }}</option>
                          }
                        </select>
                      </label>
                      <label class="field">{{ t('ui.inventory.reorderPoint') }}
                        <input name="reorderThreshold" inputmode="decimal" [(ngModel)]="reorderThreshold" [disabled]="reorderSaving" />
                      </label>
                      <button class="secondary" type="button" (click)="saveReorderPoint()" [disabled]="reorderSaving || !reorderProductId">{{ t('ui.inventory.setReorderPoint') }}</button>
                      <button class="secondary danger" type="button" (click)="clearReorderPoint()" [disabled]="reorderSaving || !reorderProductId">{{ t('ui.inventory.clearReorderPoint') }}</button>
                    </div>
                    @if (reorderError) { <aba-state-message kind="error" [description]="reorderError" /> }
                  </div>
                }
                <div class="inventory-sessions">
                  <h3>{{ t('ui.inventory.sessionsTitle') }}</h3>
                  @if (isOwner) {
                    <div class="sessions-toolbar">
                      <button class="primary" type="button" (click)="startNewSession()" [disabled]="loading || !!openCountSession()">{{ t('ui.inventory.newSession') }}</button>
                    </div>
                    <p class="muted">{{ t('ui.inventory.openSessionHint') }}</p>
                  }
                  @if (openError) { <aba-state-message kind="error" [description]="openError" /> }
                  @if (!sessions.length) {
                    <p class="muted">{{ t('ui.inventory.emptySessions') }}</p>
                  } @else {
                    @for (session of sessions; track session.id) {
                      <article class="session-card">
                        <header class="session-card-header">
                          <div>
                            <strong>{{ t('ui.inventory.openedAt') }} {{ formatRecordDate(session.opened_at, 'date') }}</strong>
                            @if (session.note) { <small class="muted">{{ session.note }}</small> }
                          </div>
                          <span class="session-status-badge" [class.status-open]="session.status === 'open'" [class.status-closed]="session.status === 'closed'">{{ session.status === 'open' ? t('ui.inventory.sessionOpen') : t('ui.inventory.sessionClosed') }}</span>
                        </header>
                        @if (session.status === 'closed' && session.report) {
                          <p class="muted">{{ t('ui.inventory.closeReport') }}: {{ t('ui.inventory.countedProducts') }} {{ session.report.lines_counted }} · {{ t('ui.inventory.variancesPosted') }} {{ session.report.variances_posted }} · {{ t('ui.inventory.totalVariance') }} {{ session.report.total_variance }}</p>
                        }
                        <div class="session-lines">
                          @for (line of session.lines; track line.id) {
                            <div class="session-line">
                              <strong>{{ line.product_name || line.product_id }}</strong>
                              <span>{{ t('ui.inventory.systemQuantity') }}: {{ line.system_quantity }}</span>
                              @if (session.status === 'open' && isOwner) {
                                <label class="field line-counted-field">{{ t('ui.inventory.countedQuantity') }}
                                  <input [name]="'counted-' + line.id" inputmode="decimal" [(ngModel)]="countDrafts[line.product_id].counted" [disabled]="countsSaving" />
                                </label>
                                <label class="field line-reason-field">{{ t('ui.inventory.reason') }}
                                  <input [name]="'reason-' + line.id" [(ngModel)]="countDrafts[line.product_id].reason" [disabled]="countsSaving" />
                                </label>
                                <span class="line-variance">{{ varianceOf(line) }}</span>
                              } @else {
                                <span>{{ t('ui.inventory.countedQuantity') }}: {{ line.counted_quantity ?? '—' }}</span>
                                @if (line.variance != null) { <span>{{ t('ui.inventory.variance') }}: {{ line.variance }}</span> }
                                @if (line.reason) { <span>{{ t('ui.inventory.reason') }}: {{ line.reason }}</span> }
                              }
                            </div>
                          }
                        </div>
                        @if (session.status === 'open' && isOwner) {
                          @if (countsError) { <aba-state-message kind="error" [description]="countsError" /> }
                          <div class="session-actions">
                            <button class="secondary" type="button" (click)="saveCounts(session)" [disabled]="countsSaving">{{ t('ui.inventory.saveCounts') }}</button>
                            <button class="primary" type="button" (click)="closeSession(session)" [disabled]="countsSaving">{{ t('ui.inventory.closeSession') }}</button>
                          </div>
                        }
                      </article>
                    }
                  }
                </div>
                <div class="inventory-transfers">
                  <h3>{{ t('ui.inventory.transfersTitle') }}</h3>
                  @if (isOwner) {
                    <form class="transfer-form" (ngSubmit)="saveTransfer()">
                      <label class="field">{{ t('ui.inventory.selectProduct') }}
                        <select name="transferProduct" [(ngModel)]="transferProductId" [disabled]="transferSaving">
                          <option value="">{{ t('ui.inventory.selectProduct') }}</option>
                          @for (product of trackedProducts(); track product.id) {
                            <option [value]="product.id">{{ product.name }}</option>
                          }
                        </select>
                      </label>
                      <label class="field">{{ t('ui.inventory.transferQuantity') }}
                        <input name="transferQuantity" inputmode="decimal" [(ngModel)]="transferQuantity" [disabled]="transferSaving" />
                      </label>
                      <label class="field">{{ t('ui.inventory.transferFrom') }}
                        <input name="transferFrom" [(ngModel)]="transferFrom" [disabled]="transferSaving" />
                      </label>
                      <label class="field">{{ t('ui.inventory.transferTo') }}
                        <input name="transferTo" [(ngModel)]="transferTo" [disabled]="transferSaving" />
                      </label>
                      <label class="field">{{ t('ui.inventory.reason') }}
                        <input name="transferReason" [(ngModel)]="transferReason" [disabled]="transferSaving" />
                      </label>
                      <button class="primary" type="submit" [disabled]="transferSaving">{{ t('ui.inventory.saveTransfer') }}</button>
                    </form>
                    @if (transferError) { <aba-state-message kind="error" [description]="transferError" /> }
                  }
                  @if (!transfers.length) {
                    <p class="muted">{{ t('ui.inventory.emptyTransfers') }}</p>
                  } @else {
                    <div class="transfer-rows">
                      @for (transfer of transfers; track transfer.id) {
                        <div class="transfer-row">
                          <strong>{{ transfer.product_name || transfer.product_id }}</strong>
                          <span>{{ transfer.quantity }}</span>
                          <span>{{ transfer.from_name }} ← {{ transfer.to_name }}</span>
                          @if (transfer.reason) { <span class="muted">{{ transfer.reason }}</span> }
                        </div>
                      }
                    </div>
                  }
                </div>
              </section>
  `,
  styles: [`
    .inventory-count{display:grid;gap:16px}
    .inventory-count h3{margin:0 0 8px;font-size:15px}
    .inventory-low-stock,.inventory-reorder,.inventory-sessions,.inventory-transfers{display:grid;gap:10px;border-top:1px solid var(--hatch-widget-border, #e5e7eb);padding-top:14px}
    .inventory-low-stock{border-top:none;padding-top:0}
    .low-stock-rows,.transfer-rows{display:grid;gap:8px}
    .low-stock-row,.transfer-row{display:flex;gap:12px;flex-wrap:wrap;align-items:center;border:1px solid var(--hatch-widget-border, #e5e7eb);border-radius:10px;padding:10px;font-size:14px}
    .low-stock-badge{border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600;background:#fef3c7;color:#92400e}
    .low-stock-badge.out-of-stock{background:#fee2e2;color:#991b1b}
    .reorder-form,.transfer-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;align-items:end}
    .reorder-form button,.transfer-form button{justify-self:start}
    .sessions-toolbar{display:flex;justify-content:flex-end}
    .session-card{border:1px solid var(--hatch-widget-border, #e5e7eb);border-radius:12px;padding:12px;display:grid;gap:10px}
    .session-card-header{display:flex;justify-content:space-between;gap:10px;align-items:start}
    .session-card-header>div{display:grid;gap:2px}
    .session-status-badge{border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600;white-space:nowrap}
    .session-status-badge.status-open{background:#dbeafe;color:#1e40af}
    .session-status-badge.status-closed{background:#dcfce7;color:#166534}
    .session-lines{display:grid;gap:8px}
    .session-line{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:end;border:1px solid var(--hatch-widget-border, #e5e7eb);border-radius:10px;padding:10px;font-size:14px}
    .line-variance{font-weight:600}
    .session-actions{display:flex;gap:8px;flex-wrap:wrap}
    @media(max-width:760px){.reorder-form,.transfer-form{grid-template-columns:minmax(0,1fr)}.session-line{grid-template-columns:minmax(0,1fr)}.session-actions button{flex:1}}
  `],
})
export class InventoryCountComponent implements OnInit, OnChanges {
  readonly businessId = input.required<string>();
  readonly userId = input.required<string>();
  readonly role = input<string | null | undefined>(undefined);
  readonly signedIn = input.required<boolean>();
  readonly products = input<readonly Product[]>([]);

  private readonly api = inject(ApiService);
  private readonly localization = inject(LocalizationService);
  private readonly inventoryLoadGuard = new WorkspaceLoadGuard();

  lowStock: LowStockItem[] = [];
  sessions: StockCountSession[] = [];
  transfers: StockTransfer[] = [];
  loading = false;
  loadError = '';
  notice = '';
  openError = '';
  countsError = '';
  countsSaving = false;
  transferError = '';
  transferSaving = false;
  reorderError = '';
  reorderSaving = false;

  countDrafts: Record<string, CountDraft> = {};

  reorderProductId = '';
  reorderThreshold = '';
  transferProductId = '';
  transferQuantity = '';
  transferFrom = '';
  transferTo = '';
  transferReason = '';

  get isOwner(): boolean {
    return this.role() === 'owner';
  }

  trackedProducts(): Product[] {
    return this.products().filter(product => product.is_stock_tracked);
  }

  openCountSession(): StockCountSession | undefined {
    return this.sessions.find(session => session.status === 'open');
  }

  ngOnInit(): void {
    void this.loadAll();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (!changes['businessId'] || changes['businessId'].firstChange) return;
    this.inventoryLoadGuard.invalidate();
    this.lowStock = [];
    this.sessions = [];
    this.transfers = [];
    this.loadError = '';
    this.loading = false;
    this.countDrafts = {};
    void this.loadAll();
  }

  private requestContext(): TenantRequestContext {
    return {
      workspaceId: this.businessId(),
      userId: this.userId(),
      role: this.role() ?? null,
      signedIn: this.signedIn(),
    };
  }

  async loadAll(): Promise<void> {
    const requestContext = this.requestContext();
    if (!requestContext.signedIn || !requestContext.userId || !requestContext.workspaceId) return;
    this.loading = true;
    this.loadError = '';
    await runTenantScopedRequest(
      this.inventoryLoadGuard,
      requestContext,
      () => this.requestContext(),
      async () => {
        const businessId = requestContext.workspaceId;
        const [lowStock, sessions, transfers] = await Promise.all([
          this.api.lowStock(businessId),
          this.api.countSessions(businessId),
          this.api.transfers(businessId),
        ]);
        return { lowStock, sessions, transfers };
      },
      {
        onSuccess: data => {
          this.lowStock = data.lowStock;
          this.sessions = data.sessions;
          this.transfers = data.transfers;
          this.syncCountDrafts();
        },
        onError: error => {
          this.lowStock = [];
          this.sessions = [];
          this.transfers = [];
          this.loadError = this.message(error) || this.t('ui.inventory.loadError');
        },
        onFinally: () => { this.loading = false; },
        onStale: () => { this.loading = false; },
      },
    );
  }

  /** Every line of the open session gets a draft (prefilled from a
      saved counted quantity) so the template never binds to a
      missing draft. */
  private syncCountDrafts(): void {
    const open = this.openCountSession();
    if (!open) return;
    for (const line of open.lines) {
      const existing = this.countDrafts[line.product_id];
      this.countDrafts[line.product_id] = {
        counted: existing?.counted ?? line.counted_quantity ?? '',
        reason: existing?.reason ?? line.reason ?? '',
      };
    }
  }

  /** Display-only variance (counted - system); the server computes
      the authoritative variance at close. */
  varianceOf(line: StockCountSession['lines'][number]): string {
    const draft = this.countDrafts[line.product_id];
    const counted = draft?.counted?.trim() || line.counted_quantity;
    if (!counted) return '';
    const variance = Number(counted) - Number(line.system_quantity);
    if (Number.isNaN(variance)) return '';
    return `${this.t('ui.inventory.variance')}: ${String(Number(variance.toFixed(3)))}`;
  }

  async startNewSession(): Promise<void> {
    if (this.openCountSession()) return;
    this.openError = '';
    try {
      const created = await this.api.openCountSession(this.businessId(), {});
      this.sessions = [created, ...this.sessions];
      this.syncCountDrafts();
    } catch (error) {
      this.openError = this.message(error) || this.t('ui.inventory.openError');
    }
  }

  private countsFor(session: StockCountSession): Array<{ product_id: string; counted_quantity: string; reason?: string | null }> {
    const counts: Array<{ product_id: string; counted_quantity: string; reason?: string | null }> = [];
    for (const line of session.lines) {
      const draft = this.countDrafts[line.product_id];
      const counted = draft?.counted?.trim() || line.counted_quantity;
      if (!counted) continue;
      counts.push({
        product_id: line.product_id,
        counted_quantity: counted,
        reason: draft?.reason?.trim() || line.reason || null,
      });
    }
    return counts;
  }

  async saveCounts(session: StockCountSession): Promise<boolean> {
    const counts = this.countsFor(session);
    if (!counts.length) {
      this.countsError = this.t('ui.inventory.needCounts');
      return false;
    }
    this.countsSaving = true;
    this.countsError = '';
    try {
      const updated = await this.api.recordCounts(this.businessId(), session.id, { counts });
      this.sessions = this.sessions.map(item => item.id === session.id ? updated : item);
      this.syncCountDrafts();
      return true;
    } catch (error) {
      this.countsError = this.message(error) || this.t('ui.inventory.saveError');
      return false;
    } finally {
      this.countsSaving = false;
    }
  }

  async closeSession(session: StockCountSession): Promise<void> {
    // Every line must have a counted quantity first — the server
    // refuses the close otherwise, and this names it in the UI.
    const missing = session.lines.filter(line => {
      const draft = this.countDrafts[line.product_id];
      return !(draft?.counted?.trim() || line.counted_quantity);
    });
    if (missing.length) {
      this.countsError = this.t('ui.inventory.closeRefused');
      return;
    }
    this.countsError = '';
    const saved = await this.saveCounts(session);
    if (!saved) return;
    this.countsSaving = true;
    try {
      const closed = await this.api.closeCountSession(this.businessId(), session.id);
      this.sessions = this.sessions.map(item => item.id === session.id ? closed : item);
      this.notice = '';
      await this.loadAll();
    } catch (error) {
      this.countsError = this.message(error) || this.t('ui.inventory.closeError');
    } finally {
      this.countsSaving = false;
    }
  }

  async saveTransfer(): Promise<void> {
    const quantity = this.transferQuantity.trim();
    if (!this.transferProductId || !quantity || !this.transferFrom.trim() || !this.transferTo.trim()) {
      this.transferError = this.t('ui.inventory.transferError');
      return;
    }
    this.transferSaving = true;
    this.transferError = '';
    try {
      const created = await this.api.createTransfer(this.businessId(), {
        product_id: this.transferProductId,
        quantity,
        from_name: this.transferFrom.trim(),
        to_name: this.transferTo.trim(),
        reason: this.transferReason.trim() || null,
      });
      this.transfers = [created, ...this.transfers];
      this.transferProductId = '';
      this.transferQuantity = '';
      this.transferFrom = '';
      this.transferTo = '';
      this.transferReason = '';
      await this.loadAll();
    } catch (error) {
      this.transferError = this.message(error) || this.t('ui.inventory.transferError');
    } finally {
      this.transferSaving = false;
    }
  }

  async saveReorderPoint(): Promise<void> {
    const threshold = this.reorderThreshold.trim();
    if (!this.reorderProductId || !threshold) return;
    this.reorderSaving = true;
    this.reorderError = '';
    try {
      await this.api.updateProduct(this.businessId(), this.reorderProductId, { reorder_point: threshold });
      this.notice = this.t('ui.inventory.reorderSaved');
      this.reorderThreshold = '';
      await this.loadAll();
    } catch (error) {
      this.reorderError = this.message(error) || this.t('ui.inventory.saveError');
    } finally {
      this.reorderSaving = false;
    }
  }

  async clearReorderPoint(): Promise<void> {
    if (!this.reorderProductId) return;
    this.reorderSaving = true;
    this.reorderError = '';
    try {
      await this.api.updateProduct(this.businessId(), this.reorderProductId, { reorder_point: null });
      this.notice = this.t('ui.inventory.reorderSaved');
      await this.loadAll();
    } catch (error) {
      this.reorderError = this.message(error) || this.t('ui.inventory.saveError');
    } finally {
      this.reorderSaving = false;
    }
  }

  private message(error: unknown): string {
    const value = error as { code?: string; message?: string };
    const message = typeof value?.message === 'string' ? value.message : '';
    const deniedMessage = message.trim();
    if (deniedMessage === 'Authentication required' || deniedMessage === 'Authenticated subject is missing') {
      return this.t('ui.m_agj0gj');
    }
    if (deniedMessage === 'Platform administrator access is not granted.') {
      return this.t('ui.m_1404mrg');
    }
    if ([
      'No active membership for this business',
      'Business role is not permitted for this operation',
      'No access to this business workspace.',
    ].includes(deniedMessage) || /^(?:forbidden|permission denied|not authorized|access denied)\b/i.test(deniedMessage)) {
      return this.t('ui.m_1nbaoyf');
    }
    if (/timed out/i.test(message)) return this.t('ui.m_1wa8x7o');
    if (message.startsWith('API_CONNECTION_FAILED:')) return this.t('ui.m_1qj0ayu');
    if (/failed to fetch|networkerror|load failed/i.test(message)) return this.t('ui.m_g15vmh');
    if (message) return message;
    return this.t('ui.m_s1b5tm');
  }

  // 3A-256 C6 rider: count-session dates render human-readably
  // (medium date) instead of raw ISO — same helper as the
  // notifications workspace.
  formatRecordDate(value: string | null | undefined, style: 'short' | 'medium' | 'date' = 'medium'): string {
    if (!value) return '—';
    const dateOnly = style === 'date' && /^\d{4}-\d{2}-\d{2}$/.test(value);
    const parsed = new Date(dateOnly ? `${value}T12:00:00` : value);
    if (!Number.isFinite(parsed.getTime())) return '—';
    const locale = this.localization.locale;
    const options: Intl.DateTimeFormatOptions = style === 'date'
      ? { dateStyle: 'medium' }
      : style === 'short'
        ? { dateStyle: 'short', timeStyle: 'short' }
        : { dateStyle: 'medium', timeStyle: 'short' };
    return this.localization.formatDate(parsed, options);
  }

  // Public: the template calls t(...) directly (same convention as the other workspaces).
  t(key: string, params?: Record<string, string | number>): string {
    return this.localization.translate(key, params);
  }
}
