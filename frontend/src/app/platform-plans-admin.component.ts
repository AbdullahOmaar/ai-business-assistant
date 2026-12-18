import { CommonModule } from '@angular/common';
import { Component, Input, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, PlatformPlan, PlatformBusinessEntitlements } from './api.service';

@Component({
  selector: 'aba-platform-plans-admin',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="plans-shell" [attr.lang]="language" [attr.dir]="language === 'ar' ? 'rtl' : 'ltr'">
      <header class="section-heading">
        <div><p class="eyebrow">{{ label('إدارة المنصة', 'PLATFORM CONTROL') }}</p><h2>{{ label('الباقات والخصائص', 'Plans & entitlements') }}</h2><p>{{ label('إدارة مركزية للباقات وحدود الاستخدام وصلاحيات كل مساحة عمل.', 'Manage plan versions, usage limits and each workspace entitlement centrally.') }}</p></div>
        <button class="outline-button" type="button" [disabled]="loading" (click)="load()">{{ label('تحديث', 'Refresh') }}</button>
      </header>

      @if (error) { <div class="notice error" role="alert">{{ error }}</div> }
      @if (success) { <div class="notice success" role="status" aria-live="polite">{{ success }}</div> }
      @if (loading && !plans.length) { <div class="empty-panel" role="status">{{ label('جارٍ تحميل الباقات…', 'Loading plans…') }}</div> }

      <section class="plan-grid" aria-label="Plan catalogue">
        @for (plan of plans; track plan.id) {
          <article class="plan-card">
            <div class="plan-card-top"><div><span class="plan-key">{{ plan.plan_key }} · v{{ plan.version }}</span><h3>{{ language === 'ar' ? plan.name_ar : plan.name_en }}</h3></div><span class="status-pill" [class.published]="plan.status === 'published'">{{ statusLabel(plan.status) }}</span></div>
            <p class="price-note">{{ label('السعر غير محدد — قرار التسعير للمالك.', 'Price unset — commercial pricing remains an Owner decision.') }}</p>
            <div class="feature-list">
              @for (key of featureKeys; track key) {
                <span [class.enabled]="plan.features[key] === true">{{ featureLabel(key) }} · {{ plan.features[key] === true ? label('مفعّل', 'On') : label('غير مفعّل', 'Off') }}</span>
              }
            </div>
            @if (objectKeys(plan.limits).length) {
              <div class="limit-list">@for (key of objectKeys(plan.limits); track key) { <span>{{ key }}: {{ plan.limits[key] }}</span> }</div>
            }
            @if (canManage && plan.status === 'draft') {
              <button class="primary-button" type="button" [disabled]="saving || !reason.trim()" (click)="publishPlan(plan)">{{ label('نشر النسخة داخليًا', 'Publish version') }}</button>
            }
          </article>
        }
        @if (!loading && !plans.length) { <div class="empty-panel">{{ label('لا توجد باقات بعد. أنشئ أول نسخة كمسودة.', 'No plans yet. Create the first draft version.') }}</div> }
      </section>

      @if (canManage) {
        <section class="admin-panels">
          <article class="panel">
            <h3>{{ label('إنشاء نسخة باقة', 'Create plan version') }}</h3>
            <p>{{ label('تبدأ كل باقة كمسودة. النسخ المنشورة غير قابلة للتعديل؛ أنشئ إصدارًا جديدًا عند التغيير.', 'Every plan starts as a draft. Published versions are immutable; create a new version to change a plan.') }}</p>
            <form (ngSubmit)="createPlan()">
              <div class="field-grid">
                <label><span>{{ label('المعرّف الداخلي', 'Plan key') }}</span><input name="planKey" [(ngModel)]="planKey" maxlength="64" pattern="[a-z0-9][a-z0-9_-]{1,63}" required></label>
                <label><span>{{ label('الاسم بالعربية', 'Arabic name') }}</span><input name="nameAr" [(ngModel)]="nameAr" maxlength="120" required></label>
                <label><span>{{ label('الاسم بالإنجليزية', 'English name') }}</span><input name="nameEn" [(ngModel)]="nameEn" maxlength="120" required></label>
              </div>
              <fieldset><legend>{{ label('الخصائص المتاحة', 'Feature entitlements') }}</legend>
                <div class="check-grid">@for (key of featureKeys; track key) { <label class="check-row"><input type="checkbox" [name]="'feature-' + key" [(ngModel)]="featureValues[key]"><span>{{ featureLabel(key) }}</span></label> }</div>
              </fieldset>
              <fieldset><legend>{{ label('حدود الاستخدام لكل دقيقة', 'Per-minute usage limits') }}</legend>
                <div class="field-grid">@for (key of limitKeys; track key) { <label><span>{{ key }}</span><input type="number" min="1" max="1000000" [name]="'limit-' + key" [(ngModel)]="limitValues[key]" [placeholder]="label('اتركه فارغًا لاستخدام الحد الافتراضي', 'Blank uses safe default')"></label> }</div>
              </fieldset>
              <label><span>{{ label('سبب التغيير (سجل التدقيق)', 'Change reason (audit log)') }}</span><textarea name="reason" [(ngModel)]="reason" maxlength="500" rows="2" required></textarea></label>
              <button class="primary-button" type="submit" [disabled]="saving || !reason.trim() || !planKey.trim() || !nameAr.trim() || !nameEn.trim()">{{ saving ? label('جارٍ الحفظ…', 'Saving…') : label('حفظ كمسودة', 'Save draft') }}</button>
            </form>
          </article>

          <article class="panel">
            <h3>{{ label('تعيين باقة لمساحة عمل', 'Assign a plan to a workspace') }}</h3>
            <form (ngSubmit)="assignPlan()">
              <label><span>{{ label('معرّف مساحة العمل', 'Workspace ID') }}</span><input name="businessId" [(ngModel)]="businessId" required></label>
              <label><span>{{ label('نسخة الباقة المنشورة', 'Published plan version') }}</span><select name="selectedPlanId" [(ngModel)]="selectedPlanId" required><option value="">{{ label('اختر باقة', 'Select a plan') }}</option>@for (plan of publishedPlans; track plan.id) { <option [value]="plan.id">{{ plan.plan_key }} v{{ plan.version }} · {{ language === 'ar' ? plan.name_ar : plan.name_en }}</option> }</select></label>
              <label><span>{{ label('الحالة', 'Lifecycle state') }}</span><select name="assignmentStatus" [(ngModel)]="assignmentStatus"><option value="active">{{ label('نشطة', 'Active') }}</option><option value="trialing">{{ label('تجربة', 'Trial') }}</option><option value="paused">{{ label('موقوفة', 'Paused') }}</option><option value="expired">{{ label('منتهية', 'Expired') }}</option></select></label>
              @if (assignmentStatus === 'trialing') { <label><span>{{ label('نهاية التجربة', 'Trial end') }}</span><input type="datetime-local" name="trialEndsAt" [(ngModel)]="trialEndsAt" required></label> }
              <label><span>{{ label('سبب التعيين', 'Assignment reason') }}</span><textarea name="assignmentReason" [(ngModel)]="assignmentReason" maxlength="500" rows="2" required></textarea></label>
              <button class="primary-button" type="submit" [disabled]="saving || !businessId.trim() || !selectedPlanId || !assignmentReason.trim() || (assignmentStatus === 'trialing' && !trialEndsAt)">{{ label('تعيين الباقة', 'Assign plan') }}</button>
            </form>
          </article>

          <article class="panel">
            <h3>{{ label('استثناءات مساحة العمل', 'Workspace overrides') }}</h3>
            <p>{{ label('الاستثناءات محددة ومؤرخة ومُسجّلة باسم المسؤول. اختر «وراثة» لإلغاء الاستثناء.', 'Overrides are scoped and audited. Choose Inherit to remove an override.') }}</p>
            <label><span>{{ label('معرّف مساحة العمل', 'Workspace ID') }}</span><input name="overrideBusinessId" [(ngModel)]="overrideBusinessId"></label>
            <div class="field-grid">
              <label><span>{{ label('الخاصية', 'Feature') }}</span><select name="overrideFeature" [(ngModel)]="overrideFeature">@for (key of featureKeys; track key) { <option [value]="key">{{ featureLabel(key) }}</option> }</select></label>
              <label><span>{{ label('القيمة', 'Value') }}</span><select name="overrideEnabled" [(ngModel)]="overrideEnabled"><option value="inherit">{{ label('وراثة', 'Inherit') }}</option><option value="true">{{ label('مفعّل', 'Enabled') }}</option><option value="false">{{ label('موقوف', 'Disabled') }}</option></select></label>
            </div>
            <button class="outline-button" type="button" [disabled]="saving || !overrideBusinessId.trim() || !overrideReason.trim()" (click)="saveFeatureOverride()">{{ label('حفظ استثناء الخاصية', 'Save feature override') }}</button>
            <div class="field-grid">
              <label><span>{{ label('حد الاستخدام', 'Usage limit') }}</span><select name="overrideLimitKey" [(ngModel)]="overrideLimitKey">@for (key of limitKeys; track key) { <option [value]="key">{{ key }}</option> }</select></label>
              <label><span>{{ label('القيمة الجديدة (فارغ = وراثة)', 'New value (blank = inherit)') }}</span><input type="number" min="1" max="1000000" name="overrideLimitValue" [(ngModel)]="overrideLimitValue"></label>
            </div>
            <label><span>{{ label('سبب الاستثناء', 'Override reason') }}</span><textarea name="overrideReason" [(ngModel)]="overrideReason" maxlength="500" rows="2"></textarea></label>
            <button class="outline-button" type="button" [disabled]="saving || !overrideBusinessId.trim() || !overrideReason.trim()" (click)="saveLimitOverride()">{{ label('حفظ استثناء الحد', 'Save limit override') }}</button>
            <button class="quiet-button" type="button" [disabled]="loadingEntitlements || !overrideBusinessId.trim()" (click)="loadEntitlements()">{{ label('عرض الاستحقاقات الفعلية', 'Inspect effective entitlements') }}</button>
            @if (entitlements) {
              <div class="entitlement-result"><strong>{{ entitlements.business_name }}</strong><small>{{ entitlements.business_id }}</small><p>{{ label('الباقة:', 'Plan:') }} {{ entitlements.assignment?.plan_key || label('الافتراضية / لا يوجد تعيين', 'Compatibility default / unassigned') }} · {{ entitlements.assignment?.status || '—' }}</p>
                <div class="check-grid">@for (key of featureKeys; track key) { <span>{{ featureLabel(key) }}: {{ entitlements.features[key]?.enabled ? label('مفعّل', 'On') : label('موقوف', 'Off') }}</span> }</div>
                <div class="limit-list">@for (key of limitKeys; track key) { <span>{{ key }}: {{ entitlements.limits[key] }}</span> }</div>
              </div>
            }
          </article>
        </section>
      } @else {
        <div class="notice">{{ label('صلاحية العرض فقط. إدارة الباقات والتعيينات والاستثناءات متاحة لمسؤول المنصة الأعلى.', 'Read-only access. Plan and tenant changes are restricted to the bootstrap Platform Super Admin.') }}</div>
      }
      <p class="footer-note">{{ label('لا توجد مدفوعات أو فوترة أو أسعار منشورة في هذه المرحلة.', 'No payment, billing or public price publication is enabled in this phase.') }}</p>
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
    .plan-card-top{display:flex;align-items:flex-start;justify-content:space-between;gap:10px}.plan-key{font-size:10px;color:var(--aba-color-text-secondary);font-weight:700}.plan-card h3,.panel h3{margin:4px 0 0;font-size:16px}.price-note,.panel p{margin:0;color:var(--aba-color-text-secondary);font-size:12px;line-height:1.6}
    .status-pill{border-radius:20px;padding:4px 9px;background:var(--aba-color-surface-subtle);font-size:10px;font-weight:800}.status-pill.published{background:var(--aba-color-success-soft,#dcfce7);color:var(--aba-color-success-text,#166534)}
    .feature-list,.limit-list,.check-grid{display:flex;flex-wrap:wrap;gap:7px}.feature-list span,.limit-list span,.check-grid>span{border:1px solid var(--aba-color-border);border-radius:8px;padding:5px 8px;font-size:11px;color:var(--aba-color-text-secondary)}.feature-list span.enabled{border-color:var(--aba-color-primary-border);background:var(--aba-color-primary-soft);color:var(--aba-color-primary-strong)}
    .admin-panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:12px}.panel form{display:grid;gap:12px}.panel label{display:grid;gap:5px;min-width:0}.panel label>span,.panel legend{font-size:11px;font-weight:700;color:var(--aba-color-text-secondary)}.panel input,.panel select,.panel textarea{width:100%;min-width:0;border:1px solid var(--aba-color-border);border-radius:9px;padding:9px 10px;background:var(--aba-color-surface);color:var(--aba-color-text-primary)}.field-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,180px),1fr));gap:10px}.panel fieldset{border:1px solid var(--aba-color-border);border-radius:10px;padding:10px;min-width:0}.check-row{display:flex!important;align-items:center;gap:8px}.check-row input{width:auto}.check-row span{color:var(--aba-color-text-primary)}.primary-button,.outline-button,.quiet-button{justify-self:start;border:1px solid var(--aba-color-border);border-radius:9px;padding:9px 12px;background:var(--aba-color-surface);color:var(--aba-color-text-primary);font-size:12px;font-weight:700}.primary-button{background:var(--aba-color-primary);border-color:var(--aba-color-primary);color:white}.primary-button:disabled,.outline-button:disabled,.quiet-button:disabled{opacity:.55;cursor:not-allowed}.notice{padding:12px;border-radius:10px;background:var(--aba-color-surface-subtle);font-size:12px}.notice.error{background:var(--aba-color-danger-soft,#fee2e2);color:var(--aba-color-danger-text,#991b1b)}.notice.success{background:var(--aba-color-success-soft,#dcfce7);color:var(--aba-color-success-text,#166534)}.empty-panel{padding:22px;border:1px dashed var(--aba-color-border);border-radius:12px;color:var(--aba-color-text-secondary);font-size:13px}.entitlement-result{display:grid;gap:8px;padding:12px;border-radius:10px;background:var(--aba-color-surface-subtle)}.entitlement-result small{overflow-wrap:anywhere;color:var(--aba-color-text-secondary)}.footer-note{font-size:11px;color:var(--aba-color-text-secondary);margin:0}
    @media(max-width:600px){.section-heading{display:grid}.plan-card-top{align-items:flex-start}.admin-panels{grid-template-columns:minmax(0,1fr)}}
  `]
})
export class PlatformPlansAdminComponent implements OnInit {
  @Input() language: 'ar' | 'en' = 'ar';
  @Input() canManage = false;

  readonly featureKeys = ['hr', 'ledger', 'byok', 'durable_engine', 'transport', 'mcp'];
  readonly limitKeys = ['ASSISTANT_CHAT', 'ASSISTANT_EXECUTION', 'CSV_IMPORT', 'MCP_TOOLS'];
  plans: PlatformPlan[] = [];
  loading = false;
  saving = false;
  loadingEntitlements = false;
  error = '';
  success = '';
  entitlements: PlatformBusinessEntitlements | null = null;

  planKey = 'starter';
  nameAr = 'أساسي';
  nameEn = 'Starter';
  featureValues: Record<string, boolean> = { hr: false, ledger: false, byok: false, durable_engine: false, transport: false, mcp: false };
  limitValues: Record<string, string> = { ASSISTANT_CHAT: '', ASSISTANT_EXECUTION: '', CSV_IMPORT: '', MCP_TOOLS: '' };
  reason = '';
  businessId = '';
  selectedPlanId = '';
  assignmentStatus: 'active' | 'trialing' | 'paused' | 'expired' = 'active';
  trialEndsAt = '';
  assignmentReason = '';
  overrideBusinessId = '';
  overrideFeature = 'hr';
  overrideEnabled: 'inherit' | 'true' | 'false' = 'inherit';
  overrideLimitKey = 'ASSISTANT_CHAT';
  overrideLimitValue = '';
  overrideReason = '';

  constructor(private readonly api: ApiService) {}

  get publishedPlans(): PlatformPlan[] { return this.plans.filter(plan => plan.status === 'published'); }

  ngOnInit(): void { void this.load(); }

  label(ar: string, en: string): string { return this.language === 'ar' ? ar : en; }

  statusLabel(status: string): string {
    const labels: Record<string, [string, string]> = {
      draft: ['مسودة', 'Draft'], published: ['منشورة', 'Published'], retired: ['مؤرشفة', 'Retired'],
    };
    const pair = labels[status];
    return pair ? this.label(pair[0], pair[1]) : status;
  }

  featureLabel(key: string): string {
    const labels: Record<string, [string, string]> = {
      hr: ['الموارد البشرية', 'HR'], ledger: ['دفتر الأستاذ', 'Ledger'],
      byok: ['مفاتيح مزود العميل', 'Customer BYOK'], durable_engine: ['محرك المهام', 'Durable engine'],
      transport: ['النقل والتوصيل', 'Transport'], mcp: ['تكامل MCP', 'MCP'],
    };
    const pair = labels[key];
    return pair ? this.label(pair[0], pair[1]) : key;
  }

  objectKeys(value: Record<string, number>): string[] { return Object.keys(value); }

  async load(): Promise<void> {
    this.loading = true;
    this.error = '';
    try { this.plans = (await this.api.platformPlans()).items; }
    catch { this.error = this.label('تعذر تحميل الباقات. تحقق من اتصال المنصة ثم أعد المحاولة.', 'Plans could not be loaded. Check the platform connection and retry.'); }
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
      this.success = this.label('تم حفظ نسخة الباقة كمسودة.', 'Plan version saved as a draft.');
      this.reason = ''; await this.load();
    } catch { this.error = this.label('لم يتم حفظ المسودة. راجع البيانات والصلاحيات.', 'Draft was not saved. Check the values and permissions.'); }
    finally { this.saving = false; }
  }

  async publishPlan(plan: PlatformPlan): Promise<void> {
    if (!this.reason.trim()) { this.error = this.label('اكتب سبب النشر أولًا.', 'Enter a reason before publishing.'); return; }
    this.saving = true; this.error = ''; this.success = '';
    try {
      await this.api.platformPublishPlan(plan.id, this.reason.trim());
      this.success = this.label('تم نشر نسخة الباقة داخليًا.', 'Plan version published internally.');
      this.reason = ''; await this.load();
    } catch { this.error = this.label('تعذر نشر نسخة الباقة.', 'Plan version could not be published.'); }
    finally { this.saving = false; }
  }

  async assignPlan(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      await this.api.platformAssignPlan(this.businessId.trim(), {
        plan_id: this.selectedPlanId, status: this.assignmentStatus,
        trial_ends_at: this.assignmentStatus === 'trialing' ? new Date(this.trialEndsAt).toISOString() : undefined,
        reason: this.assignmentReason.trim(),
      });
      this.success = this.label('تم تحديث تعيين الباقة لمساحة العمل.', 'Workspace plan assignment updated.');
      this.assignmentReason = ''; this.overrideBusinessId = this.businessId.trim(); await this.loadEntitlements();
    } catch { this.error = this.label('تعذر تعيين الباقة. تحقق من مساحة العمل والنسخة المنشورة والتواريخ.', 'Plan assignment failed. Check the workspace, published version and dates.'); }
    finally { this.saving = false; }
  }

  async saveFeatureOverride(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      const enabled = this.overrideEnabled === 'inherit' ? null : this.overrideEnabled === 'true';
      await this.api.platformSetFeatureOverride(this.overrideBusinessId.trim(), this.overrideFeature, enabled, this.overrideReason.trim());
      this.success = this.label('تم حفظ استثناء الخاصية.', 'Feature override saved.');
      await this.loadEntitlements();
    } catch { this.error = this.label('تعذر حفظ استثناء الخاصية.', 'Feature override could not be saved.'); }
    finally { this.saving = false; }
  }

  async saveLimitOverride(): Promise<void> {
    this.saving = true; this.error = ''; this.success = '';
    try {
      const value = this.overrideLimitValue.trim() ? Number(this.overrideLimitValue) : null;
      await this.api.platformSetLimitOverride(this.overrideBusinessId.trim(), this.overrideLimitKey, value, this.overrideReason.trim());
      this.success = this.label('تم حفظ استثناء حد الاستخدام.', 'Usage-limit override saved.');
      await this.loadEntitlements();
    } catch { this.error = this.label('تعذر حفظ استثناء حد الاستخدام.', 'Usage-limit override could not be saved.'); }
    finally { this.saving = false; }
  }

  async loadEntitlements(): Promise<void> {
    this.loadingEntitlements = true;
    this.error = '';
    try { this.entitlements = await this.api.platformBusinessEntitlements(this.overrideBusinessId.trim()); }
    catch { this.error = this.label('تعذر قراءة استحقاقات مساحة العمل.', 'Workspace entitlements could not be loaded.'); this.entitlements = null; }
    finally { this.loadingEntitlements = false; }
  }
}
