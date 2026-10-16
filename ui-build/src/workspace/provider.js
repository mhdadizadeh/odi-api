/** Authenticated, same-origin read provider. No fixtures, persistence, logging or bearer-token storage. */
/** @typedef {{snapshot_id:string, root:string|null, nodes:Array, edges:Array, truncated:boolean, hidden_nodes:number, hidden_edges:number}} GraphDTO */
/** @typedef {{id:number, name:string, operations:number}} MappingDTO */
/** @typedef {{snapshot_id:string, items:MappingDTO[], total:number, next_cursor:string|null}} MappingPage */
/** Counts only: browser errors and failed calls since the page opened (ADR 0042); never a URL, name or message. */
export const clientStats = {js_errors: 0, failed_4xx: 0, failed_5xx: 0, failed_network: 0};
const sentStats = {...clientStats};
export function takeClientDelta() {
  const delta = {};
  for (const key of Object.keys(clientStats)) {delta[key] = clientStats[key] - sentStats[key]; sentStats[key] = clientStats[key];}
  return delta;
}
export class ApiError extends Error {
  constructor(status) {
    super(({401: 'Your session ended. Sign in again.', 403: 'This account cannot access this resource.',
      409: 'This snapshot is no longer available. Reload the current snapshot.',
      404: 'The requested item is not available.', 422: 'The request exceeds the supported contract.'})[status]
      || 'The request failed. Retry when the service is available.');
    this.status = status;
  }
}
export function createApiProvider(fetcher = (...args) => fetch(...args)) {
  async function request(path, params = {}, {signal, body, method = 'GET'} = {}) {
    const query = new URLSearchParams(Object.entries(params).filter(([,v]) => v !== undefined && v !== null));
    let response;
    try {
      response = await fetcher('/api/' + path + (query.size ? '?' + query : ''), {
        credentials: 'same-origin', cache: 'no-store', signal, method,
        ...(body ? {headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {}),
      });
    } catch (error) {
      if (error.name === 'AbortError') throw error;
      if (!path.startsWith('ui-feedback')) clientStats.failed_network += 1;
      throw new ApiError(0);
    }
    if (!response.ok) {
      if (!path.startsWith('ui-feedback') && response.status !== 401) clientStats[response.status >= 500 ? 'failed_5xx' : 'failed_4xx'] += 1;
      throw new ApiError(response.status);
    }
    try {return await response.json();} catch {throw new ApiError(0);}
  }
  async function model(path, snapshot, params, signal) {
    const body = await request('model/' + path, {snapshot, ...params}, {signal});
    const id = body.snapshot_id ?? body.graph?.snapshot_id;
    if (id !== snapshot) throw new ApiError(409);
    return body;
  }
  return {
    session: signal => request('session', {}, {signal}),
    login: (username, password) => request('login', {}, {method: 'POST', body: {username, password}}),
    logout: () => request('logout', {}, {method: 'POST'}),
    snapshot: signal => request('model/snapshot', {}, {signal}),
    /** @returns {Promise<MappingPage>} */
    mappings: (snapshot, q, cursor, signal) => model('mappings', snapshot, {q, cursor, limit: 50}, signal),
    /** @returns {Promise<GraphDTO>} */
    graph: (snapshot, mapping, signal) => model('graph', snapshot, {mapping}, signal),
    source: (snapshot, mapping, signal) => model('mapping-source', snapshot, {mapping}, signal),
    operation: (snapshot, id, signal) => model('operations', snapshot, {id}, signal),
    expression: (snapshot, id, signal) => model('expressions', snapshot, {id}, signal),
    evidence: (snapshot, id, signal) => model('evidence', snapshot, {id}, signal),
    contexts: (snapshot, signal) => model('contexts', snapshot, {}, signal),
    physical: (snapshot, table_id, context, signal) => model('physical', snapshot, {table_id, context}, signal),
    merges: (snapshot, context, signal) => model('physical/merges', snapshot, {context}, signal),
    packages: (snapshot, signal) => model('packages', snapshot, {limit:500}, signal),
    workflow: (snapshot, packageId, signal) => model('workflow', snapshot, {package:packageId}, signal),
    inventory: (snapshot, signal) => model('inventory', snapshot, {}, signal),
    overview: (snapshot, signal) => model('overview', snapshot, {}, signal),
    atlas: (snapshot, parent, cursor, signal, lens = 'structure', limit = 100) => model('atlas', snapshot, {parent, cursor, limit, lens}, signal),
    atlasSearch: (snapshot, q, signal, lens = 'structure') => model('atlas/search', snapshot, {q, lens}, signal),
    atlasFlows: (snapshot, ids, signal) => model('atlas/flows', snapshot, {visible: ids.join(',')}, signal),
    atlasFlowDetail: (snapshot, source, target, signal) => model('atlas/flows/detail', snapshot, {source, target}, signal),
    objects: (snapshot, kind, q, cursor, signal) => model('objects', snapshot, {kind,q,cursor,limit:50}, signal),
    tables: (snapshot, q, cursor, signal) => model('lineage/tables', snapshot, {q,cursor,limit:50}, signal),
    columns: (snapshot, table, cursor, signal) => model('lineage/columns', snapshot, {table,cursor,limit:50}, signal),
    lineage: (snapshot, key, direction, depth, column, signal) => model('lineage/'+(column?'column-graph':'graph'),
      snapshot, {key,direction,depth}, signal),
    hierarchy: (snapshot,parent,cursor,signal) => model('hierarchy',snapshot,{parent,cursor,limit:50},signal),
    quality: (snapshot,cursor,signal) => model('quality',snapshot,{cursor,limit:50},signal),
    qualityMappings: (snapshot,cursor,signal) => model('quality/mappings',snapshot,{cursor,limit:50},signal),
    qualityOf: (snapshot,mapping,signal) => model('quality',snapshot,{mapping,limit:500},signal),
    profile: (snapshot,standard,mapping,signal) => model('export/'+standard,snapshot,
      standard==='substrait'?{mapping}:{},signal),
    uiVocabulary: signal => request('ui-feedback/vocabulary', {}, {signal}),
    uiReport: body => request('ui-feedback', {}, {method: 'POST', body}),
    loadPlan: (snapshot,plan,signal) => model('load-plan',snapshot,{plan},signal),
  };
}
