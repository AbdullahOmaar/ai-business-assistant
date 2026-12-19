import { PlatformTenantIdentityAdminComponent } from './platform-tenant-identity-admin.component';
import { ApiService, PlatformBusiness, PlatformTenantIdentity } from './api.service';

describe('PlatformTenantIdentityAdminComponent', () => {
  const business = { id: 'tenant-a', name: 'Alpha Retail' } as PlatformBusiness;
  const profile: PlatformTenantIdentity = {
    business_id: 'tenant-a',
    business_name: 'Alpha Retail',
    display_name_ar: 'متجر ألفا',
    display_name_en: 'Alpha Store',
    brand_mark: 'store',
    theme_preset: 'ocean',
    show_platform_name: false,
    configured: true,
    updated_at: null,
  };

  function createComponent() {
    const api = jasmine.createSpyObj<ApiService>('ApiService', [
      'platformTenantIdentity',
      'platformUpdateTenantIdentity',
    ]);
    const component = new PlatformTenantIdentityAdminComponent(api);
    component.businesses = [business];
    component.businessId = business.id;
    component.canManage = true;
    return { api, component };
  }

  it('loads the selected tenant profile without changing the tenant business name', async () => {
    const { api, component } = createComponent();
    api.platformTenantIdentity.and.resolveTo(profile);
    await component.load();
    expect(api.platformTenantIdentity).toHaveBeenCalledWith('tenant-a');
    expect(component.previewName).toBe('متجر ألفا');
    component.language = 'en';
    expect(component.previewName).toBe('Alpha Store');
    expect(business.name).toBe('Alpha Retail');
  });

  it('uses only a built-in mark glyph and restores safe defaults', () => {
    const { component } = createComponent();
    component.brandMark = 'sparkles';
    expect(component.markGlyph).toBe('✦');
    component.displayNameAr = 'Other';
    component.themePreset = 'violet';
    component.resetDraft();
    expect(component.displayNameAr).toBe('Alpha Retail');
    expect(component.displayNameEn).toBe('Alpha Retail');
    expect(component.themePreset).toBe('classic');
    expect(component.showPlatformName).toBeTrue();
  });

  it('saves only the allowlisted profile fields with an audit reason', async () => {
    const { api, component } = createComponent();
    api.platformUpdateTenantIdentity.and.resolveTo(profile);
    component.displayNameAr = 'متجر ألفا';
    component.displayNameEn = 'Alpha Store';
    component.brandMark = 'store';
    component.themePreset = 'ocean';
    component.showPlatformName = false;
    component.reason = 'Owner approved tenant identity';
    await component.save();
    expect(api.platformUpdateTenantIdentity).toHaveBeenCalledWith('tenant-a', {
      display_name_ar: 'متجر ألفا',
      display_name_en: 'Alpha Store',
      brand_mark: 'store',
      theme_preset: 'ocean',
      show_platform_name: false,
      reason: 'Owner approved tenant identity',
    });
    expect(component.success).toContain('saved');
  });

  it('does not write when the current platform role is read-only', async () => {
    const { api, component } = createComponent();
    component.canManage = false;
    component.reason = 'Should not be saved';
    await component.save();
    expect(api.platformUpdateTenantIdentity).not.toHaveBeenCalled();
  });
});
