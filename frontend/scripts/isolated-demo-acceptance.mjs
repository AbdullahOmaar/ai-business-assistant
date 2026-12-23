export const READ_ONLY_METHODS = Object.freeze(['GET', 'HEAD', 'OPTIONS']);
export function getApiDeploymentMode(payload) {
  return payload && typeof payload.deploymentMode === 'string' ? payload.deploymentMode : 'missing';
}
export function isIsolatedDemoAuthorized(signal, apiVersionPayload) {
  return signal === 'true' &&
    getApiDeploymentMode(apiVersionPayload) === 'demo' &&
    apiVersionPayload?.environment === 'preview';
}
export function validateExactAllowedOrigin(value, allowedOrigins, label = 'origin') {
  let parsed;
  try { parsed = new URL(value); } catch { throw new Error(`${label} must be an exact HTTPS origin.`); }
  if (parsed.protocol !== 'https:' || parsed.origin !== value || parsed.username || parsed.password ||
      parsed.search || parsed.hash || parsed.pathname !== '/' || !allowedOrigins.includes(value)) {
    throw new Error(`${label} is not an exact HTTPS origin in the shared allowlist.`);
  }
  return parsed.origin;
}
export function isolatedDemoRouteDecision(method, requestUrl, apiOrigin) {
  const verb = String(method).toUpperCase();
  const url = new URL(requestUrl);
  if (READ_ONLY_METHODS.includes(verb)) return 'allow-read';
  if (verb === 'POST' && url.origin === apiOrigin && url.pathname === '/api/v1/demo/session') return 'allow-synthetic-session';
  if (verb === 'POST' && url.hostname === 'identitytoolkit.googleapis.com' &&
      url.pathname === '/v1/accounts:signInWithCustomToken') return 'allow-firebase-custom-token-exchange';
  if (verb === 'POST' && url.hostname === 'securetoken.googleapis.com' && url.pathname === '/v1/token') return 'allow-firebase-token-refresh';
  return 'block';
}
export async function fetchCloudflarePreviewDeploymentSha({ accountId, projectName, apiToken, expectedCommit, fetchImpl = fetch }) {
  if (!accountId || !projectName || !apiToken) throw new Error('Cloudflare read-only deployment metadata credentials/configuration are unavailable.');
  if (!/^[a-f0-9]{40}$/.test(expectedCommit || '')) throw new Error('Expected deployment commit must be the full 40-character PR head SHA.');
  const endpoint = `https://api.cloudflare.com/client/v4/accounts/${encodeURIComponent(accountId)}/pages/projects/${encodeURIComponent(projectName)}/deployments?env=preview&per_page=100`;
  const response = await fetchImpl(endpoint, {
    method: 'GET',
    headers: { Authorization: `Bearer ${apiToken}`, Accept: 'application/json' },
    cache: 'no-store',
  });
  if (!response.ok) throw new Error(`Cloudflare deployment metadata returned HTTP ${response.status}.`);
  const payload = await response.json();
  if (payload?.success !== true || !Array.isArray(payload.result)) throw new Error('Cloudflare deployment metadata response is invalid.');
  const matches = payload.result.filter(deployment => deployment?.environment === 'preview' &&
    deployment?.deployment_trigger?.metadata?.commit_hash === expectedCommit);
  if (!matches.length) throw new Error('No Cloudflare Preview deployment reports the exact PR head commit.');
  matches.sort((a, b) => String(b.created_on || '').localeCompare(String(a.created_on || '')));
  const deployment = matches[0];
  if (deployment?.latest_stage?.status !== 'success') throw new Error('The matching Cloudflare Preview deployment has not completed successfully.');
  return { sha: deployment.deployment_trigger.metadata.commit_hash, deploymentId: String(deployment.id || ''), deploymentUrl: String(deployment.url || '') };
}
