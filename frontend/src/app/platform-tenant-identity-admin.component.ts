import { CommonModule } from '@angular/common';
import { Component, Input, OnInit } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ApiService, PlatformBusiness, PlatformTenantIdentity } from './api.service';

@Component({
  selector: 'aba-platform-tenant-identity-admin',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="identity-shell" [attr.lang]="language" [attr.dir]="language === 'ar' ? 'rtl' : 'ltr'">
      <header class="section-heading">
        <div>
          <p class="eyebrow">{{ language === 'ar' ? 'هوية العميل' : 'Tenant identity' }}</p>
          <h2>{{ language === 'ar' ? 'اسم المنصة والمظهر لكل عميل' : 'Workspace name and appearance' }}</h2>
          <p>{{ language === 'ar' ? 'هوية آمنة باستخدام قوالب معتمدة، دون CSS أو روابط صور خارجية.' : 'Safe identity using approved presets only; no custom CSS or external image URLs.' }}</p>
        </div>
        <button class="outline-button" type="button" [disabled]="loading" (click)="load()">
          {{ language === 'ar' ? 'تحديث' : 'Refresh' }}
        </button>
      </header>

      @if (error) { <div class="notice error" role="alert">{{ error }}</div> }
      @if (success) { <div class="notice success" role="status" aria-live="polite">{{ success }}</div> }

      <article class="panel">
        <label>
          <span>{{ language === 'ar' ? 'مساحة العمل' : 'Workspace' }}</span>
          <select name="businessId" [(ngModel)]="businessId" (ngModelChange)="selectBusiness($event)" [disabled]="loading">
            <option value="">{{ language === 'ar' ? 'اختر مساحة عمل' : 'Select a workspace' }}</option>
            @for (business of businesses; track business.id) {
              <option [value]="business.id">{{ business.name }}</option>
            }
          </select>
        </label>

        @if (loading) { <p class="muted" role="status">{{ language === 'ar' ? 'جارٍ تحميل الهوية…' : 'Loading identity…' }}</p> }

        @if (identityLoaded) {
          @if (canManage) {
            <form class="identity-form" (ngSubmit)="save()">
              <div class="field-grid">
                <label>
                  <span>{{ language === 'ar' ? 'الاسم بالعربية' : 'Arabic display name' }}</span>
                  <input name="displayNameAr" [(ngModel)]="displayNameAr" maxlength="120" />
                </label>
                <label>
                  <span>{{ language === 'ar' ? 'الاسم بالإنجليزية' : 'English display name' }}</span>
                  <input name="displayNameEn" [(ngModel)]="displayNameEn" maxlength="120" />
                </label>
                <label>
                  <span>{{ language === 'ar' ? 'العلامة البصرية' : 'Brand mark' }}</span>
                  <select name="brandMark" [(ngModel)]="brandMark">
                    <option value="initials">{{ language === 'ar' ? 'الأحرف الأولى' : 'Initials' }}</option>
                    <option value="briefcase">{{ language === 'ar' ? 'أعمال' : 'Briefcase' }}</option>
                    <option value="store">{{ language === 'ar' ? 'متجر' : 'Store' }}</option>
                    <option value="factory">{{ language === 'ar' ? 'مصنع' : 'Factory' }}</option>
                    <option value="sparkles">{{ language === 'ar' ? 'لمعة' : 'Sparkles' }}</option>
                    <option value="leaf">{{ language === 'ar' ? 'ورقة' : 'Leaf' }}</option>
                  </select>
                </label>
                <label>
                  <span>{{ language === 'ar' ? 'قالب الألوان' : 'Theme preset' }}</span>
                  <select name="themePreset" [(ngModel)]="themePreset">
                    <option value="classic">{{ language === 'ar' ? 'كلاسيكي' : 'Classic' }}</option>
                    <option value="ocean">{{ language === 'ar' ? 'محيط' : 'Ocean' }}</option>
                    <option value="forest">{{ language === 'ar' ? 'غابة' : 'Forest' }}</option>
                    <option value="violet">{{ language === 'ar' ? 'بنفسجي' : 'Violet' }}</option>
                    <option value="sand">{{ language === 'ar' ? 'رملي' : 'Sand' }}</option>
                  </select>
                </label>
              </div>
              <label class="check-row">
                <input type="checkbox" name="showPlatformName" [(ngModel)]="showPlatformName" />
                <span>{{ language === 'ar' ? 'إظهار هوية AIBA في واجهة العميل' : 'Show AIBA platform identity in the workspace' }}</span>
              </label>
              <label>
                <span>{{ language === 'ar' ? 'سبب التغيير (للتدقيق)' : 'Change reason (audit)' }}</span>
                <textarea name="reason" [(ngModel)]="reason" rows="2" maxlength="500" required></textarea>
              </label>
              <div class="actions">
                <button class="primary-button" type="submit" [disabled]="saving || !businessId || reason.trim().length < 3">
                  {{ saving ? (language === 'ar' ? 'جارٍ الحفظ…' : 'Saving…') : (language === 'ar' ? 'حفظ الهوية' : 'Save identity') }}
                </button>
                <button class="outline-button" type="button" [disabled]="saving" (click)="resetDraft()">
                  {{ language === 'ar' ? 'استعادة الافتراضي' : 'Reset to defaults' }}
                </button>
              </div>
            </form>
          } @else {
            <p class="muted">{{ language === 'ar' ? 'العرض فقط؛ تعديل هوية العملاء متاح لمسؤول المنصة الأعلى.' : 'Read only; tenant identity changes require the platform super-admin.' }}</p>
          }
          <section class="preview" [attr.data-theme]="themePreset" aria-live="polite">
            <div class="preview-mark">{{ markGlyph }}</div>
            <div class="preview-copy">
              <strong>{{ previewName }}</strong>
              @if (showPlatformName) { <small>AIBA · AI Business Assistant</small> }
            </div>
            <span class="preview-chip">{{ themePreset }}</span>
          </section>
        }
      </article>
      <p class="footer-note">{{ language === 'ar' ? 'الأسماء الفارغة ترجع تلقائيًا لاسم مساحة العمل. لا يتم تحميل صور أو تنسيقات من مصادر خارجية.' : 'Blank names fall back to the workspace name. No external images or styles are loaded.' }}</p>
    </section>
  `,
  styles: [`
    :host{display:block;min-width:0;color:var(--aba-color-text-primary,#172033)}
    *{box-sizing:border-box}button,input,select,textarea{font:inherit}
    .identity-shell{display:grid;gap:16px;min-width:0}
    .section-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:14px}
    .section-heading h2{margin:0;font-size:22px}.section-heading p:not(.eyebrow){margin:7px 0 0;color:var(--aba-color-text-secondary);line-height:1.6}
    .eyebrow{margin:0 0 6px;color:var(--aba-color-primary);font-size:10px;font-weight:800}
    .panel{display:grid;gap:14px;background:var(--aba-color-surface);border:1px solid var(--aba-color-border);border-radius:14px;padding:16px;min-width:0}
    label{display:grid;gap:6px;min-width:0}label>span{font-size:12px;font-weight:700;color:var(--aba-color-text-secondary)}
    input,select,textarea{width:100%;min-width:0;border:1px solid var(--aba-color-border-strong);border-radius:9px;padding:10px;background:var(--aba-color-surface);color:var(--aba-color-text-primary)}
    .field-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
    .identity-form{display:grid;gap:12px}.check-row{display:flex;align-items:center;gap:9px}.check-row input{width:18px;height:18px;flex:0 0 auto}
    .actions{display:flex;gap:9px;flex-wrap:wrap}.primary-button,.outline-button{min-height:42px;border-radius:9px;padding:9px 14px;font-weight:700;cursor:pointer}
    .primary-button{border:1px solid var(--aba-color-primary);background:var(--aba-color-primary);color:#fff}.outline-button{border:1px solid var(--aba-color-border-strong);background:var(--aba-color-surface);color:var(--aba-color-text-primary)}
    .preview{--preview-accent:var(--aba-color-primary);display:flex;align-items:center;gap:12px;padding:14px;border:1px solid var(--aba-color-border);border-radius:12px;background:var(--aba-color-surface-subtle)}
    .preview[data-theme="ocean"]{--preview-accent:#0369a1}.preview[data-theme="forest"]{--preview-accent:#15803d}.preview[data-theme="violet"]{--preview-accent:#7c3aed}.preview[data-theme="sand"]{--preview-accent:#a16207}
    .preview-mark{display:grid;place-items:center;width:42px;height:42px;border-radius:12px;background:var(--preview-accent);color:#fff;font-weight:800}
    .preview-copy{display:grid;gap:3px;min-width:0}.preview-copy strong{overflow-wrap:anywhere}.preview-copy small,.muted,.footer-note{color:var(--aba-color-text-secondary);font-size:12px}
    .preview-chip{margin-inline-start:auto;border:1px solid var(--preview-accent);border-radius:999px;padding:5px 9px;color:var(--preview-accent);font-size:11px;font-weight:800}
    .footer-note{margin:0;line-height:1.6}
    @media(max-width:640px){.section-heading{display:grid}.field-grid{grid-template-columns:minmax(0,1fr)}}
  `]
})
export class PlatformTenantIdentityAdminComponent implements OnInit {
  @Input() language: 'ar' | 'en' = 'ar';
  @Input() businesses: PlatformBusiness[] = [];
  @Input() canManage = false;

  businessId = '';
  displayNameAr = '';
  displayNameEn = '';
  brandMark: PlatformTenantIdentity['brand_mark'] = 'initials';
  themePreset: PlatformTenantIdentity['theme_preset'] = 'classic';
  showPlatformName = true;
  reason = '';
  loading = false;
  saving = false;
  error = '';
  success = '';
  identityLoaded = false;

  constructor(private readonly api: ApiService) {}

  ngOnInit(): void {
    if (this.businesses.length) {
      this.businessId = this.businesses[0].id;
      void this.load();
    }
  }

  get markGlyph(): string {
    const glyphs: Record<PlatformTenantIdentity['brand_mark'], string> = {
      initials: 'A', briefcase: '▣', store: '⌂', factory: '▥', sparkles: '✦', leaf: '❋',
    };
    return glyphs[this.brandMark] || 'A';
  }

  get previewName(): string {
    const chosen = this.language === 'ar' ? this.displayNameAr : this.displayNameEn;
    return chosen.trim() || this.businesses.find(item => item.id === this.businessId)?.name || 'AIBA';
  }

  async selectBusiness(id: string): Promise<void> {
    this.businessId = id;
    await this.load();
  }

  async load(): Promise<void> {
    if (!this.businessId) { this.identityLoaded = false; return; }
    this.loading = true;
    this.error = '';
    this.success = '';
    this.identityLoaded = false;
    try {
      const profile = await this.api.platformTenantIdentity(this.businessId);
      this.displayNameAr = profile.display_name_ar;
      this.displayNameEn = profile.display_name_en;
      this.brandMark = profile.brand_mark;
      this.themePreset = profile.theme_preset;
      this.showPlatformName = profile.show_platform_name;
      this.identityLoaded = true;
    } catch (error) {
      this.error = error instanceof Error ? error.message : (this.language === 'ar' ? 'تعذر تحميل الهوية.' : 'Could not load tenant identity.');
    } finally {
      this.loading = false;
    }
  }

  resetDraft(): void {
    const businessName = this.businesses.find(item => item.id === this.businessId)?.name || '';
    this.displayNameAr = businessName;
    this.displayNameEn = businessName;
    this.brandMark = 'initials';
    this.themePreset = 'classic';
    this.showPlatformName = true;
    this.reason = this.language === 'ar' ? 'استعادة هوية المنصة الافتراضية' : 'Restore default tenant identity';
  }

  async save(): Promise<void> {
    if (!this.canManage || !this.businessId || this.saving || this.reason.trim().length < 3) return;
    this.saving = true;
    this.error = '';
    this.success = '';
    try {
      const profile = await this.api.platformUpdateTenantIdentity(this.businessId, {
        display_name_ar: this.displayNameAr,
        display_name_en: this.displayNameEn,
        brand_mark: this.brandMark,
        theme_preset: this.themePreset,
        show_platform_name: this.showPlatformName,
        reason: this.reason.trim(),
      });
      this.displayNameAr = profile.display_name_ar;
      this.displayNameEn = profile.display_name_en;
      this.reason = '';
      this.success = this.language === 'ar' ? 'تم حفظ هوية مساحة العمل.' : 'Workspace identity saved.';
    } catch (error) {
      this.error = error instanceof Error ? error.message : (this.language === 'ar' ? 'تعذر حفظ الهوية.' : 'Could not save tenant identity.');
    } finally {
      this.saving = false;
    }
  }
}
