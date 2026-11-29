import assert from 'node:assert/strict';
import test from 'node:test';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { FEATURE_CATALOG as SOURCE_FEATURE_CATALOG, RELEASE_HISTORY as SOURCE_RELEASE_HISTORY } from './release-guide.ts';

const testDirectory = dirname(fileURLToPath(import.meta.url));
const repositoryRoot = resolve(testDirectory, '../../..');
const frontendRoot = existsSync(resolve(repositoryRoot, 'frontend/package.json'))
  ? resolve(repositoryRoot, 'frontend')
  : resolve(testDirectory, '../..');
const hasBackendPackage = existsSync(resolve(repositoryRoot, 'backend/pyproject.toml'));
const frontendPackage = JSON.parse(readFileSync(resolve(frontendRoot, 'package.json'), 'utf8'));
const buildInfo = readFileSync(resolve(frontendRoot, 'src/app/build-info.ts'), 'utf8');
const serviceWorker = readFileSync(resolve(frontendRoot, 'public/sw.js'), 'utf8');
const arabicDictionary = JSON.parse(readFileSync(resolve(frontendRoot, 'public/i18n/ar.json'), 'utf8')) as Record<string, unknown>;
const englishDictionary = JSON.parse(readFileSync(resolve(frontendRoot, 'public/i18n/en.json'), 'utf8')) as Record<string, unknown>;

function translation(dictionary: Record<string, unknown>, key: string): string {
  let value: unknown = dictionary;
  for (const segment of key.split('.')) {
    assert.ok(value && typeof value === 'object' && segment in value, `Missing translation key: ${key}`);
    value = (value as Record<string, unknown>)[segment];
  }
  assert.equal(typeof value, 'string', `Translation must be a string: ${key}`);
  return value as string;
}

const FEATURE_CATALOG = SOURCE_FEATURE_CATALOG.map(section => ({
  ...section,
  titleAr: translation(arabicDictionary, section.titleKey),
  titleEn: translation(englishDictionary, section.titleKey),
  noteAr: translation(arabicDictionary, section.noteKey),
  noteEn: translation(englishDictionary, section.noteKey),
  features: section.features.map(feature => ({
    ...feature,
    titleAr: translation(arabicDictionary, feature.titleKey),
    titleEn: translation(englishDictionary, feature.titleKey),
    detailAr: translation(arabicDictionary, feature.detailKey),
    detailEn: translation(englishDictionary, feature.detailKey),
  })),
}));

const RELEASE_HISTORY = SOURCE_RELEASE_HISTORY.map(release => ({
  ...release,
  titleAr: translation(arabicDictionary, release.titleKey),
  titleEn: translation(englishDictionary, release.titleKey),
  changesAr: release.changes.map(key => translation(arabicDictionary, key)),
  changesEn: release.changes.map(key => translation(englishDictionary, key)),
}));


test('Vercel Web build stamps commit metadata before Angular compilation', () => {
  const vercelConfig = JSON.parse(readFileSync(resolve(frontendRoot, 'vercel.json'), 'utf8'));
  assert.equal(vercelConfig.buildCommand, 'node scripts/write-build-info.mjs && ng build');
  assert.equal(vercelConfig.outputDirectory, 'dist/ai-business-assistant/browser');
});

test('feature catalogue has unique sections and bilingual user-facing content', () => {
  const ids = FEATURE_CATALOG.map((section) => section.id);

  assert.ok(ids.length > 0);
  assert.equal(new Set(ids).size, ids.length);

  for (const section of FEATURE_CATALOG) {
    assert.ok(section.titleAr.trim(), `Arabic section title missing: ${section.id}`);
    assert.ok(section.titleEn.trim(), `English section title missing: ${section.id}`);
    assert.ok(section.noteAr.trim(), `Arabic section note missing: ${section.id}`);
    assert.ok(section.noteEn.trim(), `English section note missing: ${section.id}`);
    assert.ok(section.features.length > 0, `Section has no features: ${section.id}`);

    for (const feature of section.features) {
      assert.ok(feature.titleAr.trim(), `Arabic feature title missing: ${section.id}`);
      assert.ok(feature.titleEn.trim(), `English feature title missing: ${section.id}`);
      assert.ok(feature.detailAr.trim(), `Arabic feature detail missing: ${section.id}`);
      assert.ok(feature.detailEn.trim(), `English feature detail missing: ${section.id}`);
    }
  }
});

test('release history has unique semantic versions in newest-first order', () => {
  const versions = RELEASE_HISTORY.map((release) => release.version);
  const parse = (version: string) => {
    assert.match(version, /^\d+\.\d+\.\d+$/, `Invalid semantic version: ${version}`);
    return version.split('.').map(Number);
  };

  assert.ok(versions.length > 0);
  assert.equal(new Set(versions).size, versions.length);

  for (let index = 1; index < versions.length; index += 1) {
    const previous = parse(versions[index - 1]);
    const current = parse(versions[index]);
    const previousValue = previous[0] * 1_000_000 + previous[1] * 1_000 + previous[2];
    const currentValue = current[0] * 1_000_000 + current[1] * 1_000 + current[2];
    assert.ok(previousValue > currentValue, `${versions[index - 1]} must precede ${versions[index]}`);
  }
});

test('every release has concise Arabic and English titles and matching change lists', () => {
  for (const release of RELEASE_HISTORY) {
    assert.ok(release.titleAr.trim(), `Arabic release title missing: ${release.version}`);
    assert.ok(release.titleEn.trim(), `English release title missing: ${release.version}`);
    assert.ok(release.changesAr.length > 0, `Arabic changes missing: ${release.version}`);
    assert.equal(
      release.changesAr.length,
      release.changesEn.length,
      `Arabic/English change count differs: ${release.version}`,
    );
    assert.ok(release.changesAr.every((change) => change.trim().length > 0));
    assert.ok(release.changesEn.every((change) => change.trim().length > 0));
  }
});

test('v1.3.0 release notes cover invoice payments, opening stock, and the feature guide', () => {
  const release = RELEASE_HISTORY.find((entry) => entry.version === '1.3.0');

  assert.ok(release, 'v1.3.0 release notes are missing');
  assert.match(release.changesEn.join(' '), /invoice/i);
  assert.match(release.changesEn.join(' '), /opening quantities/i);
  assert.match(release.changesEn.join(' '), /in-app.*guide/i);
});


test('current frontend release metadata is consistent in the configured project root', () => {
  const packageLock = JSON.parse(readFileSync(resolve(frontendRoot, 'package-lock.json'), 'utf8'));
  const escapedVersion = frontendPackage.version.replaceAll('.', '\\.');
  assert.match(frontendPackage.version, /^\d+\.\d+\.\d+$/);
  assert.equal(frontendPackage.name, 'ai-business-assistant-frontend');
  assert.equal(packageLock.version, frontendPackage.version);
  assert.equal(packageLock.packages[''].version, frontendPackage.version);
  assert.match(buildInfo, new RegExp("(?:version:\\s*'" + escapedVersion + "'|\\\"version\\\":\\\"" + escapedVersion + "\\\")"));
  assert.match(serviceWorker, new RegExp("const CACHE_NAME = 'aba-shell-v" + escapedVersion + "-[^']+';"));
  assert.equal(RELEASE_HISTORY[0].version, frontendPackage.version);
  assert.match(RELEASE_HISTORY[0].changesEn.join(' '), new RegExp("version " + escapedVersion, 'i'));
  const previousRelease = RELEASE_HISTORY.find((release) => release.version === '1.3.4');
  assert.ok(previousRelease, 'v1.3.4 release notes are missing');
  const earlierRelease = RELEASE_HISTORY.find((release) => release.version === '1.3.3');
  assert.ok(earlierRelease, 'v1.3.3 release notes are missing');
  assert.match(earlierRelease.changesEn.join(' '), /Vercel frontend-root/i);
  const olderRelease = RELEASE_HISTORY.find((release) => release.version === '1.3.2');
  assert.ok(olderRelease, 'v1.3.2 release notes are missing');
  assert.match(olderRelease.changesEn.join(' '), /Platform Admin/i);
  assert.match(olderRelease.changesEn.join(' '), /audit/i);
});

if (hasBackendPackage) {
  test('frontend and backend release metadata stay aligned according to the release scope', () => {
    const backendPackage = readFileSync(resolve(repositoryRoot, 'backend/pyproject.toml'), 'utf8');
    const backendApp = readFileSync(resolve(repositoryRoot, 'backend/app/main.py'), 'utf8');

    const expectedApiVersion = RELEASE_HISTORY[0].apiVersion ?? frontendPackage.version;
    assert.match(backendPackage, new RegExp('^version = "' + expectedApiVersion + '"$', 'm'));
    assert.match(backendApp, new RegExp('version="' + expectedApiVersion + '"'));
  });
}


test('feature catalogue covers every current user-facing destination group', () => {
  const ids = new Set(FEATURE_CATALOG.map(section => section.id));
  for (const id of [
    'workspace', 'customers', 'products', 'invoices', 'payments', 'finance',
    'employees-payroll', 'assistant', 'admin', 'suppliers', 'purchasing',
    'notifications', 'recurring', 'taxes', 'integrity', 'health', 'audit',
  ]) {
    assert.ok(ids.has(id), `Current destination is missing from the feature guide: ${id}`);
  }
  assert.equal(ids.size, 17);
});

test('feature guide preserves operational and financial limitations', () => {
  const sections = new Map(FEATURE_CATALOG.map(section => [section.id, section] as const));
  const purchasing = sections.get('purchasing')!;
  assert.match(purchasing.noteEn, /receiving.*stock movements/i);
  assert.match(purchasing.noteEn, /does not provide supplier bills or supplier payments/i);

  const notifications = sections.get('notifications')!;
  assert.match(notifications.noteEn, /metadata and status only/i);
  assert.match(notifications.noteEn, /requires a configured provider and deployed delivery worker/i);
  assert.match(notifications.features.map(feature => feature.detailEn).join(' '), /does not confirm delivery/i);

  const recurring = sections.get('recurring')!;
  assert.match(recurring.noteEn, /schedule settings only/i);
  assert.match(recurring.noteEn, /does not mean an invoice was generated/i);

  const taxes = sections.get('taxes')!;
  assert.match(taxes.noteEn, /saved tax totals/i);
  assert.match(taxes.noteEn, /does not recalculate historical taxes/i);

  const integrity = sections.get('integrity')!;
  assert.match(integrity.noteEn, /read-only/i);
  assert.match(integrity.noteEn, /does not correct or mutate records automatically/i);

  const health = sections.get('health')!;
  assert.match(health.noteEn, /reveals no secrets and changes no business data/i);
});


test('finance guide distinguishes preliminary operating result and incurred expenses from cash and net profit', () => {
  const finance = FEATURE_CATALOG.find(section => section.id === 'finance');
  assert.ok(finance);
  assert.match(finance.noteEn, /issued-invoice revenue and recorded expenses/i);
  assert.match(finance.noteEn, /does not deduct cost of goods sold or represent cash collected/i);
  assert.match(finance.features.map(feature => feature.detailEn).join(' '), /does not mark the expense as paid/i);
  assert.match(finance.features.map(feature => feature.titleEn).join(' '), /Preliminary operating result/);
});


test('feature catalogue describes bilingual transaction and operational status labels', () => {
  const sections = new Map(FEATURE_CATALOG.map(section => [section.id, section] as const));
  const payments = sections.get('payments')!;
  assert.match(payments.features.map(feature => feature.titleEn).join(' '), /Payment method labels/);
  assert.match(payments.features.map(feature => feature.detailEn).join(' '), /selected language/i);

  const finance = sections.get('finance')!;
  assert.match(finance.features.map(feature => feature.detailEn).join(' '), /category names use the selected language/i);

  const purchasing = sections.get('purchasing')!;
  assert.match(purchasing.features.map(feature => feature.titleEn).join(' '), /Purchase-order status labels/);

  const notifications = sections.get('notifications')!;
  assert.match(notifications.features.map(feature => feature.detailEn).join(' '), /types and statuses in the selected language/i);

  const health = sections.get('health')!;
  assert.match(health.features.map(feature => feature.detailEn).join(' '), /operational status shown in the selected language/i);
});


test('admin guide documents bilingual audit action and target labels', () => {
  const admin = FEATURE_CATALOG.find(section => section.id === 'admin');
  assert.ok(admin);
  assert.match(admin.features.map(feature => feature.detailEn).join(' '), /action and target labels use the selected language/i);
});


test('customer guide documents bilingual statement event labels', () => {
  const customers = FEATURE_CATALOG.find(section => section.id === 'customers');
  assert.ok(customers);
  assert.match(customers.features.map(feature => feature.detailEn).join(' '), /event types shown in the selected language/i);
});


test('feature guide documents searchable bilingual mobile navigation without overstating access control', () => {
  const workspace = FEATURE_CATALOG.find(section => section.id === 'workspace');
  assert.ok(workspace);
  const featureText = workspace.features.map(feature => feature.detailEn).join(' ');
  assert.match(featureText, /search the Home module directory or open More on mobile/i);
  assert.match(featureText, /destinations available to your current role/i);
});

test('customer guide documents bilingual directory search, sorting, and incremental loading', () => {
  const customers = FEATURE_CATALOG.find(section => section.id === 'customers');
  assert.ok(customers);
  const detail = customers.features.map(feature => feature.detailEn).join(' ');
  assert.match(detail, /search by name, email, or phone/i);
  assert.match(detail, /sort the directory/i);
  assert.match(detail, /next page/i);
});

test('product guide accurately describes the non-stock filter and catalogue controls', () => {
  const products = FEATURE_CATALOG.find(section => section.id === 'products');
  assert.ok(products);
  const detail = products.features.map(feature => feature.detailEn).join(' ');
  assert.match(detail, /stock-tracked vs non-stock items/i);
  assert.match(detail, /sort by name, SKU, price, or stock/i);
  assert.match(detail, /clear a filter even when it has no matches/i);
  assert.doesNotMatch(detail, /Services filter/i);
});
