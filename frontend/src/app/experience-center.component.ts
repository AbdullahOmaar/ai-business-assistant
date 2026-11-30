// 3A-965 EXC: the public Experience Center — a signed-out page inside
// the app, OUTSIDE the signed-in workspace shell (no core navigation
// entry; reached from the auth screen). Presentational, like the auth
// screen (3A-921 F1d): the shell keeps the whole demo-login flow and
// its state; this component renders the intro, the headline
// capabilities and the demo entry. All copy lives in the i18n catalog
// (experience.*) — no inline UI copy here.
//
// Designed disabled state (owner's dormant-features rule): while demo
// access is not enabled on the API, POST /api/v1/demo/session answers
// 404 (docs/PUBLIC_DEMO_ACCESS.md) and the center shows the designed
// "not enabled yet" state — never the raw English server detail, never
// a stack. Other failures surface through the shell's handled message
// pattern, exactly like the auth screen.
import { Component, EventEmitter, inject, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { LocalizationService } from './localization.service';
import { AbaStateMessageComponent } from './shared/ui/aba-state-message.component';

// The documented disabled signal for the demo endpoint: HTTP 404 with
// the not-enabled detail (docs/PUBLIC_DEMO_ACCESS.md). The status is
// the primary check; the exact detail is a fallback in case a proxy
// rewrites the status on the way through.
export function isDemoAccessDisabledError(error: unknown): boolean {
  const value = error as { status?: unknown; message?: unknown } | null;
  if (!value || typeof value !== 'object') return false;
  if (value.status === 404) return true;
  return typeof value.message === 'string' && value.message.trim() === 'Demo access is not enabled.';
}

@Component({
  selector: 'aba-experience-center',
  standalone: true,
  imports: [CommonModule, AbaStateMessageComponent],
  template: `
<main class="experience-card">
  <div class="language-row"><button class="secondary language-toggle" type="button" (click)="toggleLanguageRequest.emit()">{{ language === 'ar' ? t('common.languages.english') : t('common.languages.arabic') }}</button></div>
  <div class="experience-identity">
    <img class="experience-character" src="identity/loader-character.png" alt="" aria-hidden="true">
    <span class="experience-app-name">{{ t('common.app_title') }}</span>
  </div>
  <p class="eyebrow">{{ t('experience.eyebrow') }}</p>
  <h1>{{ t('experience.title') }}</h1>
  <p class="experience-intro">{{ t('experience.intro') }}</p>
  <h2 class="experience-section-title">{{ t('experience.capabilitiesTitle') }}</h2>
  <ul class="experience-capabilities">
    <li>
      <span class="experience-capability-icon" aria-hidden="true">▤</span>
      <div><strong>{{ t('experience.capability.invoices.title') }}</strong><p>{{ t('experience.capability.invoices.text') }}</p></div>
    </li>
    <li>
      <span class="experience-capability-icon" aria-hidden="true">✦</span>
      <div><strong>{{ t('experience.capability.assistant.title') }}</strong><p>{{ t('experience.capability.assistant.text') }}</p></div>
    </li>
    <li>
      <span class="experience-capability-icon" aria-hidden="true">◔</span>
      <div><strong>{{ t('experience.capability.reports.title') }}</strong><p>{{ t('experience.capability.reports.text') }}</p></div>
    </li>
    <li>
      <span class="experience-capability-icon" aria-hidden="true">☰</span>
      <div><strong>{{ t('experience.capability.ledger.title') }}</strong><p>{{ t('experience.capability.ledger.text') }}</p></div>
    </li>
  </ul>
  @if (demoDisabled) {
    <aba-state-message kind="info" [title]="t('experience.disabled.title')" [description]="t('experience.disabled.text')" />
  } @else {
    <button class="demo-login-button" type="button" (click)="demoLoginRequest.emit()" [disabled]="loading">
      <span class="demo-login-icon" aria-hidden="true">✦</span>
      <span>{{ loading ? t('demo.login.loading') : t('experience.demoButton') }}</span>
      <span class="demo-login-arrow" aria-hidden="true">←</span>
    </button>
    <p class="demo-login-note">{{ t('demo.login.note') }}</p>
    @if (error) { <aba-state-message kind="error" [description]="error" /> }
  }
  <button class="text-button" type="button" (click)="backRequest.emit()">{{ t('experience.back') }}</button>
  <div class="experience-release-meta">
    <span class="version-pill">UI v{{ appVersion }}</span>
    <p class="release-line">{{ releaseLineLabel }}</p>
  </div>
</main>
  `,
  styles: [`
.language-row{display:flex;justify-content:flex-end;margin-bottom:8px}
.language-toggle{min-height:38px}
.experience-card{width:min(540px,calc(100% - 30px));margin:8vh auto;background:var(--aba-color-surface,#fff);border:1px solid #e5e7eb;border-radius:20px;padding:clamp(22px,5vw,42px);box-shadow:0 20px 70px #0f172a0b}
.experience-card h1{font-size:clamp(17px,8vw,28px);letter-spacing:-.8px;margin:8px 0;overflow-wrap:normal}
.eyebrow{font-size:10px;letter-spacing:1.6px;font-weight:800;color:var(--aba-color-text-tertiary,#6b7280);margin:0 0 8px}
.experience-identity{display:flex;align-items:center;gap:12px;margin-bottom:18px}
.experience-character{width:52px;height:52px;object-fit:contain;flex:none}
.experience-app-name{font-size:19px;font-weight:800;letter-spacing:-.3px}
.experience-intro{font-size:13px;color:var(--aba-color-text-secondary,#475569);line-height:1.8;margin:0 0 20px}
.experience-section-title{font-size:13px;font-weight:800;margin:0 0 10px;color:var(--aba-color-text-primary,#172033)}
.experience-capabilities{list-style:none;margin:0 0 20px;padding:0;display:grid;gap:10px}
.experience-capabilities li{display:flex;gap:11px;align-items:flex-start;padding:12px 13px;border:1px solid #e5e7eb;border-radius:14px;background:var(--aba-color-surface-subtle,#f8fafc)}
.experience-capabilities strong{display:block;font-size:13px;line-height:1.45;color:var(--aba-color-text-primary,#172033)}
.experience-capabilities p{margin:3px 0 0;font-size:12px;line-height:1.65;color:var(--aba-color-text-secondary,#64748b)}
.experience-capability-icon{display:grid;flex:0 0 34px;width:34px;height:34px;place-items:center;border-radius:10px;background:var(--aba-color-primary-soft,#ecfdf5);color:var(--aba-color-primary-strong,#115e59);font-size:17px;font-weight:900}
.demo-login-button{width:100%;min-height:54px;margin-top:4px;padding:0 16px;display:flex;align-items:center;justify-content:center;gap:10px;border:1.5px solid #0f766e;border-radius:14px;background:var(--aba-color-surface,#fff);color:#0f766e;font:inherit;font-size:14px;font-weight:800;transition:background .18s ease,opacity .18s ease}
.demo-login-button:hover:not(:disabled){background:#f0fdfa}
.demo-login-button:focus-visible{outline:3px solid #0f766e;outline-offset:3px}
.demo-login-button:disabled{opacity:.65;cursor:wait}
.demo-login-icon{font-size:19px}
.demo-login-arrow{margin-inline-start:auto;font-size:18px}
.demo-login-note{margin:7px 0 0;text-align:center;font-size:10px;color:var(--aba-color-text-tertiary,#64748b)}
.text-button{border:0;background:transparent;color:var(--aba-color-primary,#0f766e);font-size:11px;font-weight:700;padding:15px 0 0;cursor:pointer}
.experience-release-meta{display:grid;justify-items:center;gap:7px;width:100%;min-width:0;margin:20px 0 0;direction:inherit;text-align:center}
.version-pill{display:inline-flex;align-items:center;justify-content:center;padding:6px 9px;border:1px solid #cbd5e1;border-radius:999px;background:var(--aba-color-surface-subtle,#f8fafc);color:var(--aba-color-text-muted,#334155);font-size:11px;font-weight:800;white-space:nowrap;font-variant-numeric:tabular-nums}
.release-line{display:block;margin:0;color:var(--aba-color-text-primary,#0f172a);font-size:13.5px;font-weight:600;line-height:1.6;text-align:center}
.experience-card{margin:0 auto}
  `],
})
export class ExperienceCenterComponent {
  @Input() loading = false;
  @Input() error = '';
  @Input() demoDisabled = false;
  @Input() language: 'ar' | 'en' = 'ar';
  @Input() appVersion = '';
  @Input() releaseLineLabel = '';

  @Output() demoLoginRequest = new EventEmitter<void>();
  @Output() backRequest = new EventEmitter<void>();
  @Output() toggleLanguageRequest = new EventEmitter<void>();

  private readonly localization = inject(LocalizationService);

  // Public: the template calls t(...) directly (same convention as the other workspaces).
  t(key: string, params?: Record<string, string | number>): string {
    return this.localization.translate(key, params);
  }
}
