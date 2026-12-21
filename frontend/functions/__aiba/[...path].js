import { proxyAibaApiRequest } from '../../scripts/pages-api-proxy.mjs';

export async function onRequest(context) {
  return proxyAibaApiRequest(context.request);
}
