import { CommonModule } from '@angular/common';
import { Component, Input, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { LocalizationService } from './localization.service';
import { ApiService, PlatformPlan, PlatformBusinessEntitlements } from './api.service';

@Component({
  selector: 'aba-platform-plans-admin',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="plans-shell" [attr.lang]="language" [attr.dir]="language === 'ar' ? 'rtl' : 'ltr'">
      <header class="section-heading">
        <div><p class="eyebrow">{{ t('app.platformPlans.copy.platformControl') }}</p><h2>{{ t('app.platformPlans.copy.title') }}</h2><p>{{ t('app.platformPlans.copy.description') }}</p></div>
        <button class="outline-button" type="button" [disabled]="loading" (click)="load()">{{ t('app.platformPlans.copy.refresh') }}</button>
      </header>

      @if (error) { <div class="notice error" role="alert">{{ error }}</div> }
      @if (success) { <div class="notice success" role="status" aria-live="polite">{{ success }}</div> }
      @if (loading && !plans.length) { <div class="empty-panel" role="status">{{ t('app.platformPlans.copy.loading') }}</div> }

      <section class="plan-grid" aria-label="Plan catalogue">
        @for (plan of plans; track plan.id) {
          <article class="plan-card">
            <div class="plan-card-top"><div><span class="plan-key">{{ plan.plan_key }} · v{{ plan.version }}</span><h3>{{ language === 'ar' ? plan.name_ar : plan.name_en }}</h3></div><span class="status-pill" [class.published]="plan.status === 'published'">{{ statusLabel(plan.status) }}</span></div>
            @if (plan.price_amount !== null && plan.currency_code) {
              <p class="price-note">{{ t('app.platformPlans.copy.configuredPrice') }}: {{ plan.price_amount }} {{ plan.currency_code }}</p>
            } @else {
              <p class="price-note">{{ t('app.platformPlans.copy.priceUnset') }}</p>
            }
            @if (plan.is_default_trial) {
              <p class="price-note" role="status">{{ t('app.platformPlans.copy.defaultTrialSelected') }}</p>
            } @else if (canManage && plan.status === 'published') {
              <button class="outline-button" type="button" [disabled]="saving || !reason.trim()" (click)="setDefaultTrialPlan(plan)">{{ t('app.platformPlans.copy.setDefaultTrial') }}</button>
            }
            <div class="feature-list">
              @for (key of featureKeys; track key) {
                <span [class.enabled]="plan.features[key] === true">{{ featureLabel(key) }} · {{ plan.features[key] === true ? t('app.platformPlans.copy.on') : t('app.platformPlans.copy.off') }}</span>
              }
            </div>
            @if (objectKeys(plan.limits).length) {
              <div class="limit-list">@for (key of objectKeys(plan.limits); track key) { <span>{{ key }}: {{ plan.limits[key] }}</span> }</div>
            }
            @if (canManage && plan.status === 'draft') {
              @if (draftEdits[plan.id]; as draft) {
                <form class="draft-edit-form" (ngSubmit)="updateDraft(plan)">
                  <h4>{{ t('app.platformPlans.copy.editDraft') }}</h4>
                  <div class="field-grid">
                    <label><span>{{ t('app.platformPlans.copy.arabicName') }}</span><input [name]="'draft-ar-' + plan.id" [(ngModel)]="draft.name_ar" maxlength="120" required></label>
                    <label><span>{{ t('app.platformPlans.copy.englishName') }}</span><input [name]="'draft-en-' + plan.id" [(ngModel)]="draft.name_en" maxlength="120" required></label>
                    <label><span>{{ t('app.platformPlans.copy.priceAmount') }}</span><input type="number" min="0" step="0.01" [name]="'draft-price-' + plan.id" [(ngModel)]="draft.price_amount"></label>
                    <label><span>{{ t('app.platformPlans.copy.currencyCode') }}</span><select [name]="'draft-currency-' + plan.id" [(ngModel)]="draft.currency_code"><option value="">{{ t('app.platformPlans.copy.selectCurrency') }}</option><option value="EGP">EGP</option><option value="SAR">SAR</option><option value="AED">AED</option><option value="USD">USD</option><option value="EUR">EUR</option><option value="GBP">GBP</option></select></label>
                  </div>
                  <p class="price-note">{{ t('app.platformPlans.copy.pricePairHint') }}</p>
                  <fieldset><legend>{{ t('app.platformPlans.copy.features') }}</legend>
                    <div class="check-grid">@for (key of featureKeys; track key) { <label class="check-row"><input type="checkbox" [name]="'draft-feature-' + plan.id + '-' + key" [(ngModel)]="draft.features[key]"><span>{{ featureLabel(key) }}</span></label> }</div>
                  </fieldset>
                  <fieldset><legend>{{ t('app.platformPlans.copy.limitsPerMinute') }}</legend>
                    <div class="field-grid">@for (key of limitKeys; track key) { <label><span>{{ key }}</span><input type="number" min="1" max="1000000" [name]="'draft-limit-' + plan.id + '-' + key" [(ngModel)]="draft.limits[key]" [placeholder]="t('app.platformPlans.copy.defaultLimit')"></label> }</div>
                  </fieldset>
                  <label><span>{{ t('app.platformPlans.copy.auditReason') }}</span><textarea [name]="'draft-reason-' + plan.id" [(ngModel)]="draft.reason" maxlength="500" rows="2" required></textarea></label>
                  <button class="outline-button" type="submit" [disabled]="saving || !draft.reason.trim() || !draft.name_ar.trim() || !draft.name_en.trim() || !draftPriceValid(plan.id)">{{ t('app.platformPlans.copy.saveDraftChanges') }}</button>
                </form>
              }
              <button class="primary-button" type="button" [disabled]="saving || !reason.trim()" (click)="publishPlan(plan)">{{ t('app.platformPlans.copy.publishVersion') }}</button>
            }
          </article>
        }
        @if (!loading && !plans.length) { <div class="empty-panel">{{ t('app.platformPlans.copy.empty') }}</div> }
      </section>

      @if (canManage) {
        <section class="admin-panels">
          <article class="panel">
            <h3>{{ t('app.platformPlans.copy.createPlan') }}</h3>
            <p>{{ t('app.platformPlans.copy.createPlanHint') }}</p>
            <form (ngSubmit)="createPlan()">
              <div class="field-grid">
                <label><span>{{ t('app.platformPlans.copy.planKey') }}</span><input name="planKey" [(ngModel)]="planKey" maxlength="64" pattern="[a-z0-9][a-z0-9_-]{1,63}" required></label>
                <label><span>{{ t('app.platformPlans.copy.arabicName') }}</span><input name="nameAr" [(ngModel)]="nameAr" maxlength="120" required></label>
                <label><span>{{ t('app.platformPlans.copy.englishName') }}</span><input name="nameEn" [(ngModel)]="nameEn" maxlength="120" required></label>
              </div>
              <fieldset><legend>{{ t('app.platformPlans.copy.features') }}</legend>
                <div class="check-grid">@for (key of featureKeys; track key) { <label class="check-row"><input type="checkbox" [name]="'feature-' + key" [(ngModel)]="featureValues[key]"><span>{{ featureLabel(key) }}</span></label> }</div>
              </fieldset>
              <fieldset><legend>{{ t('app.platformPlans.copy.limitsPerMinute') }}</legend>
                <div class="field-grid">@for (key of limitKeys; track key) { <label><span>{{ key }}</span><input type="number" min="1" max="1000000" [name]="'limit-' + key" [(ngModel)]="limitValues[key]" [placeholder]="t('app.platformPlans.copy.defaultLimit')"></label> }</div>
              </fieldset>
              <label><span>{{ t('app.platformPlans.copy.auditReason') }}</span><textarea name="reason" [(ngModel)]="reason" maxlength="500" rows="2" required></textarea></label>
              <button class="primary-button" type="submit" [disabled]="saving || !reason.trim() || !planKey.trim() || !nameAr.trim() || !nameEn.trim()">{{ saving ? t('app.platformPlans.copy.saving') : t('app.platformPlans.copy.saveDraft') }}</button>
            </form>
          </article>

          <article class="panel">
            <h3>{{ t('app.platformPlans.copy.assignPlan') }}</h3>
            <form (ngSubmit)="assignPlan()">
              <label><span>{{ t('app.platformPlans.copy.workspaceId') }}</span><input name="businessId" [(ngModel)]="businessId" required></label>
              <label><span>{{ t('app.platformPlans.copy.publishedPlanVersion') }}</span><select name="selectedPlanId" [(ngModel)]="selectedPlanId" required><option value="">{{ t('app.platformPlans.copy.selectPlan') }}</option>@for (plan of publishedPlans; track plan.id) { <option [value]="plan.id">{{ plan.plan_key }} v{{ plan.version }} · {{ language === 'ar' ? plan.name_ar : plan.name_en }}</option> }</select></label>
              <label><span>{{ t('app.platformPlans.copy.lifecycleState') }}</span><select name="assignmentStatus" [(ngModel)]="assignmentStatus"><option value="active">{{ t('app.platformPlans.copy.active') }}</option><option value="trialing">{{ t('app.platformPlans.copy.trial') }}</option><option value="paused">{{ t('app.platformPlans.copy.paused') }}</option><option value="expired">{{ t('app.platformPlans.copy.expired') }}</option></select></label>
              @if (assignmentStatus === 'trialing') { <p class="price-note">{{ t('app.platformPlans.copy.trial') }}</p> }
              <label><span>{{ t('app.platformPlans.copy.assignmentReason') }}</span><textarea name="assignmentReason" [(ngModel)]="assignmentReason" maxlength="500" rows="2" required></textarea></label>
              <button class="primary-button" type="submit" [disabled]="saving || !businessId.trim() || !selectedPlanId || !assignmentReason.trim()">{{ t('app.platformPlans.copy.assign') }}</button>
            </form>
          </article>

          <article class="panel">
            <h3>{{ t('app.platformPlans.copy.workspaceOverrides') }}</h3>
            <p>{{ t('app.platformPlans.copy.overridesHint') }}</p>
            <label><span>{{ t('app.platformPlans.copy.workspaceId') }}</span><input name="overrideBusinessId" [(ngModel)]="overrideBusinessId"></label>
            <div class="field-grid">
              <label><span>{{ t('app.platformPlans.copy.feature') }}</span><select name="overrideFeature" [(ngModel)]="overrideFeature">@for (key of featureKeys; track key) { <option [value]="key">{{ featureLabel(key) }}</option> }</select></label>
              <label><span>{{ t('app.platformPlans.copy.value') }}</span><select name="overrideEnabled" [(ngModel)]="overrideEnabled"><option value="inherit">{{ t('app.platformPlans.copy.inherit') }}</option><option value="true">{{ t('app.platformPlans.copy.enabled') }}</option><option value="false">{{ t('app.platformPlans.copy.disabled') }}</option></select></label>
            </div>
            <button class="outline-button" type="button" [disabled]="saving || !overrideBusinessId.trim() || !overrideReason.trim()" (click)="saveFeatureOverride()">{{ t('app.platformPlans.copy.saveFeatureOverride') }}</button>
            <div class="field-grid">
              <label><span>{{ t('app.platformPlans.copy.usageLimit') }}</span><select name="overrideLimitKey" [(ngModel)]="overrideLimitKey">@for (key of limitKeys; track key) { <option [value]="key">{{ key }}</option> }</select></label>
              <label><span>{{ t('app.platformPlans.copy.newLimitValue') }}</span><input type="number" min="1" max="1000000" name="overrideLimitValue" [(ngModel)]="overrideLimitValue"></label>
            </div>
            <label><span>{{ t('app.platformPlans.copy.overrideReason') }}</span><textarea name="overrideReason" [(ngModel)]="overrideReason" maxlength="500" rows="2"></textarea></label>
            <button class="outline-button" type="button" [disabled]="saving || !overrideBusinessId.trim() || !overrideReason.trim()" (click)="saveLimitOverride()">{{ t('app.platformPlans.copy.saveLimitOverride') }}</button>
            <button class="quiet-button" type="button" [disabled]="loadingEntitlements || !overrideBusinessId.trim()" (click)="loadEntitlements()">{{ t('app.platformPlans.copy.inspectEntitlements') }}</button>
            @if (entitlements) {
              <div class="entitlement-result"><strong>{{ entitlements.business_name }}</strong><small>{{ entitlements.business_id }}</small><p>{{ t('app.platformPlans.copy.planLabel') }} {{ entitlements.assignment?.plan_key || t('app.platformPlans.copy.compatibilityDefault') }} · {{ entitlements.assignment?.status || '—' }}</p>
                <div class="check-grid">@for (key of featureKeys; track key) { <span>{{ featureLabel(key) }}: {{ entitlements.features[key]?.enabled ? t('app.platformPlans.copy.on') : t('app.platformPlans.copy.off') }}</span> }</div>
                <div class="limit-list">@for (key of limitKeys; track key) { <span>{{ key }}: {{ entitlements.limits[key] }}</span> }</div>
              </div>
            }
          </article>
        </section>
      } @else {
        <div class="notice">{{ t('app.platformPlans.copy.readOnly') }}</div>
      }
      <p class="footer-note">{{ t('app.platformPlans.copy.noPayments') }}</p>
    </section>
  `,
  styles: [`
    :host{display:block;min-width:0;color:var(--aba-color-text-primary,#172033)}
    *{box-sizing:border-box}button,input,select,textarea{font:inherit}
    .plans-shell{display:grid;gap:16px;min-width:0}
    .section-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:16px}
    .section-heading h2{margin:0;font-size:22px}.section-heading p:not(.eyebrow){margin:7px 0 0;color:var(--aba-color-text-secondary,#5d6878);line-height:1.6}
    .eyebrow{margin:0 0 6px;color:var(--aba-color-primary,#0f766e);font-size:10px;font-weight:800;letter-spacing:.1em}
    .plan-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:12px}
    .plan-card,.panel{min-width:0;background:var(--aba-color-surface,#fff);border:1px solid var(--aba-color-border,#e5eaf1);border-radius:14px;padding:16px;display:grid;gap:12px}
    .plan-card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}.plan-key{font-size:10px;color:var(--aba-color-text-secondary);font-weight:700}.plan-card h3,.panel h3{margin:4px 0 0;font-size:16px}.price-note,.panel p{margin:0;color:var(--aba-color-text-secondary);font-size:12px;line-height:1.6}.draft-edit-form{display:grid;gap:10px;padding-top:12px;border-top:1px solid var(--aba-color-border)}.draft-edit-form h4{margin:0;font-size:13px}.draft-edit-form label{display:grid;gap:5px;min-width:0}.draft-edit-form label>span,.draft-edit-form legend{font-size:11px;font-weight:700;color:var(--aba-color-text-secondary)}.draft-edit-form input,.draft-edit-form select,.draft-edit-form textarea{width:100%;min-width:0;border:1px solid var(--aba-color-border);border-radius:9px;padding:9px 10px;background:var(--aba-color-surface);color:var(--aba-color-text-primary)}.draft-edit-form fieldset{border:1px solid var(--aba-color-border);border-radius:10px;padding:10px;min-width:0}.draft-edit-form .check-row{display:flex;align-items:center;gap:8px}.draft-edit-form .check-row input{width:auto}
    .status-pill{border-radius:20px;padding:4px 9px;background:var(--aba-color-surface-subtle);font-size:10px;font-weight:800}.status-pill.published{background:var(--aba-color-success-soft,#dcfce7);color:var(--aba-color-success-text,#166534)}
    .feature-list,.limit-list,.check-grid{display:flex;flex-wrap:wrap;gap:7px}.feature-list span,.limit-list span,.check-grid>span{border:1px solid var(--aba-color-border);border-radius:8px;padding:5px 8px;font-size:11px;color:var(--aba-color-text-secondary)}.feature-list span.enabled{border-color:var(--aba-color-primary-border);background:var(--aba-color-primary-soft);color:var(--aba-color-primary-strong)}
    .admin-panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:12px}.panel form{display:grid;gap:12px}.panel label{display:grid;gap:5px;min-width:0}.panel label>span,.panel legend{font-size:11px;font-weight:700;color:var(--aba-color-text-secondary)}.panel input,.panel select,.panel textarea{width:100%;min-width:0;border:1px solid var(--aba-color-border);border-radius:9px;padding:9px 10px;background:var(--aba-color-surface);color:var(--aba-color-text-primary)}.field-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:10px}.panel fieldset{border:1px solid var(--aba-color-border);border-radius:10px;padding:10px;min-width:0}.check-row{display:flex!important;align-items:center;gap:8px}.check-row input{width:auto}.check-row span{color:var(--aba-color-text-primary)}.primary-button,.outline-button,.quiet-button{justify-self:start;border:1px solid var(--aba-color-border);border-radius:9px;padding:9px 12px;background:var(--aba-color-surface);color:var(--aba-color-text-primary);font-size:12px;font-weight:700}.primary-button{background:var(--aba-color-primary);border-color:var(--aba-color-primary);color:white}.primary-button:disabled,.outline-button:disabled,.quiet-button:disabled{opacity:.55;cursor:not-allowed}.notice{padding:12px;border-radius:10px;background:var(--aba-color-surface-subtle);font-size:12px}.notice.error{background:var(--aba-color-danger-soft,#fee2e2);color:var(--aba-color-danger-text,#991b1b)}.notice.success{background:var(--aba-color-success-soft,#dcfce7);color:var(--aba-color-success-text,#166534)}.empty-panel{padding:22px;border:1px dashed var(--aba-color-border);border-radius:12px;color:var(--aba-color-text-secondary);font-size:13px}.entitlement-result{display:grid;gap:8px;padding:12px;border-radius:10px;background:var(--aba-color-surface-subtle)}.entitlement-result small{overflow-wrap:anywhere;color:var(--aba-color-text-secondary)}.footer-note{font-size:11px;color:var(--aba-color-text-secondary);margin:0}
    @media(max-width:600px){.section-heading{display:grid}.plan-card-top{align-items:flex-start}.admin-panels{grid-template-columns:minmax(0,1fr)}}
  `]
})
export class PlatformPlansAdminComponent implements OnInit {
  @Input() language: 'ar' | 'en' = 'ar';
  @Input() canManage = false;

  readonly featureKeys = ['hr', 'ledger', 'byok', 'durable_engine', 'transport', 'mcp', 'invoices', 'inventory', 'accounting', 'catalog'];
  readonly limitKeys = ['ASSISTANT_CHAT', 'ASSISTANT_EXECUTION', 'CSV_IMPORT', 'MCP_TOOLS', 'whatsapp.service.basic.monthly', 'whatsapp.service.growth.monthly', 'whatsapp.service.pro.monthly', 'whatsapp.offer.basic.monthly', 'whatsapp.offer.growth.monthly', 'whatsapp.offer.pro.monthly', 'whatsapp.topup.messages', 'whatsapp.topup.egp_minor', 'whatsapp.topup.sar_minor', 'whatsapp.trial_days'];
  plans: PlatformPlan[] = [];
  loading = false;
  saving = false;
  loadingEntitlements = false;
  error = '';
  success = '';
  entitlements: PlatformBusinessEntitlements | null = null;
  draftEdits: Record<string, { name_ar: string; name_en: string; price_amount: string; currency_code: string; features: Record<string, boolean>; limits: Record<string, string>; reason: string }> = {};

  planKey = '';
  nameAr = '';
  nameEn = '';
  featureValues: Record<string, boolean> = { hr: false, ledger: false, byok: false, durable_engine: false, transport: false, mcp: false, invoices: false, inventory: false, accounting: false, catalog: false };
  limitValues: Record<string, string> = Object.fromEntries(['ASSISTANT_CHAT', 'ASSISTANT_EXECUTION', 'CSV_IMPORT', 'MCP_TOOLS', 'whatsapp.service.basic.monthly', 'whatsapp.service.growth.monthly', 'whatsapp.service.pro.monthly', 'whatsapp.offer.basic.monthly', 'whatsapp.offer.growth.monthly', 'whatsapp.offer.pro.monthly', 'whatsapp.topup.messages', 'whatsapp.topup.egp_minor', 'whatsapp.topup.sar_minor', 'whatsapp.trial_days'].map(key => [key, '']));
  reason = '';
  businessId = '';
  selectedPlanId = '';
  assignmentStatus: 'active' | 'trialing' | 'paused' | 'expired' = 'active';
  assignmentReason = '';
  overrideBusinessId = '';
  overrideFeature = 'hr';
  overrideEnabled: 'inherit' | 'true' | 'false' = 'inherit';
  overrideLimitKey = 'ASSISTANT_CHAT';
  overrideLimitValue = '';
  overrideReason = '';

  constructor(private readonly api: ApiService, private readonly localization: LocalizationService) {}

  get publishedPlans(): PlatformPlan[] { return this.plans.filter(plan => plan.status === 'published'); }

  ngOnInit(): void { void this.load(); }

  t(key: string): string { return this.localization.translate(key); }

  statusLabel(status: string): string {
    const keys: Record<string, string> = {
      draft: 'app.platformPlans.status.draft',
      published: 'app.platformPlans.status.published',
      retired: 'app.platformPlans.status.retired',
    };
    return keys[status] ? this.t(keys[status]) : status;
  }

  featureLabel(key: string): string {
    const keys: Record<string, string> = {
      hr: 'app.platformPlans.feature.hr',
      ledger: 'app.platformPlans.feature.ledger',
      byok: 'app.platformPlans.feature.byok',
      durable_engine: 'app.platformPlans.feature.durableEngine',
      transport: 'app.platformPlans.feature.transport',
      mcp: 'app.platformPlans.feature.mcp',
      invoices: 'app.platformPlans.feature.invoices',
      inventory: 'app.platformPlans.feature.inventory',
      accounting: 'app.platformPlans.feature.accounting',
      catalog: 'app.platformPlans.feature.catalog',
    };
    return keys[key] ? this.t(keys[key]) : key;
  }

  objectKeys(value: Record<string, number>): string[] { return Object.keys(value); }

  async load(): Promise<void> {
    this.loading = true;
    this.error = '';
    try {
      this.plans = (await this.api.platformPlans()).items;
      this.draftEdits = Object.fromEntries(this.plans.filter(plan => plan.status === 'draft').map(plan => [
        plan.id,
        {
          name_ar: plan.name_ar,
          name_en: plan.name_en,
          price_amount: plan.price_amount ?? '',
          currency_code: plan.currency_code ?? '',
          features: { ...plan.features },
          limits: Object.fromEntries(this.limitKeys.map(key => [key, plan.limits[key]?.toString() ?? ''])),
          reason: '',
        },
      ]));
    }
    catch { this.error = this.t('app.platformPlans.copy.loadFailed'); }
    finally { this.loading = false; }
  }

  async createPlan(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      const limits: Record<string, number> = {};
      for (const [key, raw] of Object.entries(this.limitValues)) if (raw.trim()) limits[key] = Number(raw);
      await this.api.platformCreatePlan({
        plan_key: this.planKey.trim(), name_ar: this.nameAr.trim(), name_en: this.nameEn.trim(),
        features: { ...this.featureValues }, limits, reason: this.reason.trim(),
      });
      this.success = this.t('app.platformPlans.copy.draftSaved');
      this.reason = ''; await this.load();
    } catch { this.error = this.t('app.platformPlans.copy.draftSaveFailed'); }
    finally { this.saving = false; }
  }

  draftPriceValid(planId: string): boolean {
    const draft = this.draftEdits[planId];
    if (!draft) return false;
    return (!draft.price_amount.trim() && !draft.currency_code) || (!!draft.price_amount.trim() && !!draft.currency_code);
  }

  async updateDraft(plan: PlatformPlan): Promise<void> {
    const draft = this.draftEdits[plan.id];
    if (!draft || !this.draftPriceValid(plan.id) || !draft.reason.trim()) return;
    this.saving = true; this.error = ''; this.success = '';
    try {
      const limits: Record<string, number> = {};
      for (const [key, raw] of Object.entries(draft.limits)) {
        if (!raw.trim()) continue;
        const value = Number(raw);
        if (!Number.isInteger(value) || value < 1 || value > 1_000_000) {
          throw new Error(this.t('app.platformPlans.copy.invalidLimit'));
        }
        limits[key] = value;
      }
      const price = draft.price_amount.trim();
      await this.api.platformUpdatePlan(plan.id, {
        name_ar: draft.name_ar.trim(),
        name_en: draft.name_en.trim(),
        features: { ...draft.features },
        limits,
        price_amount: price || null,
        currency_code: price ? draft.currency_code.toUpperCase() : null,
        reason: draft.reason.trim(),
      });
      this.success = this.t('app.platformPlans.copy.draftUpdated');
      await this.load();
    } catch (error) {
      this.error = error instanceof Error && error.message === this.t('app.platformPlans.copy.invalidLimit')
        ? error.message : this.t('app.platformPlans.copy.draftUpdateFailed');
    } finally { this.saving = false; }
  }

  async publishPlan(plan: PlatformPlan): Promise<void> {
    if (!this.reason.trim()) { this.error = this.t('app.platformPlans.copy.publishReasonRequired'); return; }
    this.saving = true; this.error = ''; this.success = '';
    try {
      await this.api.platformPublishPlan(plan.id, this.reason.trim());
      this.success = this.t('app.platformPlans.copy.published');
      this.reason = ''; await this.load();
    } catch { this.error = this.t('app.platformPlans.copy.publishFailed'); }
    finally { this.saving = false; }
  }

  async setDefaultTrialPlan(plan: PlatformPlan): Promise<void> {
    if (plan.status !== 'published' || !this.reason.trim()) return;
    this.saving = true; this.error = ''; this.success = '';
    try {
      await this.api.platformSetDefaultTrialPlan(plan.id, this.reason.trim());
      this.success = this.t('app.platformPlans.copy.defaultTrialSaved');
      this.reason = ''; await this.load();
    } catch { this.error = this.t('app.platformPlans.copy.defaultTrialFailed'); }
    finally { this.saving = false; }
  }

  async assignPlan(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      await this.api.platformAssignPlan(this.businessId.trim(), {
        plan_id: this.selectedPlanId, status: this.assignmentStatus,
        trial_ends_at: undefined,
        reason: this.assignmentReason.trim(),
      });
      this.success = this.t('app.platformPlans.copy.assignmentSaved');
      this.assignmentReason = ''; this.overrideBusinessId = this.businessId.trim(); await this.loadEntitlements();
    } catch { this.error = this.t('app.platformPlans.copy.assignmentFailed'); }
    finally { this.saving = false; }
  }

  async saveFeatureOverride(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      const enabled = this.overrideEnabled === 'inherit' ? null : this.overrideEnabled === 'true';
      await this.api.platformSetFeatureOverride(this.overrideBusinessId.trim(), this.overrideFeature, enabled, this.overrideReason.trim());
      this.success = this.t('app.platformPlans.copy.featureOverrideSaved');
      await this.loadEntitlements();
    } catch { this.error = this.t('app.platformPlans.copy.featureOverrideFailed'); }
    finally { this.saving = false; }
  }

  async saveLimitOverride(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      const value = this.overrideLimitValue.trim() ? Number(this.overrideLimitValue) : null;
      await this.api.platformSetLimitOverride(this.overrideBusinessId.trim(), this.overrideLimitKey, value, this.overrideReason.trim());
      this.success = this.t('app.platformPlans.copy.limitOverrideSaved');
      await this.loadEntitlements();
    } catch { this.error = this.t('app.platformPlans.copy.limitOverrideFailed'); }
    finally { this.saving = false; }
  }

  async loadEntitlements(): Promise<void> {
    this.loadingEntitlements = true;
    this.error = '';
    try { this.entitlements = await this.api.platformBusinessEntitlements(this.overrideBusinessId.trim()); }
    catch { this.error = this.t('app.platformPlans.copy.entitlementsLoadFailed'); this.entitlements = null; }
    finally { this.loadingEntitlements = false; }
  }
}
