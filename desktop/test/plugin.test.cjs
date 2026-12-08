const test = require('node:test');
const assert = require('node:assert/strict');
const {registerReviewTools} = require('../plugin.cjs');

function setup(outcome = 'allowed-once') {
  const tools = new Map(), calls = [];
  const ctx = {
    tools: {register(tool) {tools.set(tool.name, tool);}},
    workingDirectory: {ensure: async a => a.cwd},
    approval: {request: async req => {calls.push(['approval', req.toolName]); return outcome;}}
  };
  const invoke = async (cwd, args) => {calls.push([cwd, args]); return {seen: args.action};};
  registerReviewTools(ctx, x => x, {bash: invoke, domain: invoke});
  return {tools, calls, exec: {agent: {cwd: 'E:/示例'}, signal: new AbortController().signal}};
}

test('the current session workspace owns every command; no user-supplied cwd override', async () => {
  const {tools,calls,exec} = setup();
  const result = await tools.get('review_bash').execute({action:'search', query:'health', cwd:'C:/elsewhere'}, exec);
  assert.equal(JSON.parse(result).seen,'search');
  assert.equal(calls[0][0], exec.agent.cwd);
  assert.equal(calls[0][1].cwd,undefined);
});

test('a declined full review never dispatches the scanner', async () => {
  const {tools,calls,exec} = setup('rejected');
  const result = await tools.get('release_assessment').execute({},exec);
  assert.equal(JSON.parse(result).status,'not_run');
  assert.deepEqual(calls, [['approval','release_assessment']]);
});

test('the release verdict only comes from the approved service', async () => {
  const {tools,calls,exec} = setup();
  await tools.get('release_assessment').execute({},exec);
  assert.equal(calls[1][1].action,'full');
});

test('rule search and scoped checks can run independently of a full review', async () => {
  const {tools,calls,exec} = setup();
  await tools.get('release_rules').execute({query:'dependency declarations'},exec);
  await tools.get('release_check').execute({check:'fastapi'},exec);
  assert.deepEqual(calls.map(c=>c[1].action), ['rules','check']);
});

test('snapshot testing requires an approval for its exact node and commit pair', async () => {
  const {tools,calls,exec} = setup();
  const selected = {node:'tests/test_main.py::test_health',base:'HEAD~1',head:'HEAD'};
  await tools.get('release_test').execute(selected,exec);
  assert.deepEqual(calls[0], ['approval','release_test']);
  assert.deepEqual(calls[1], [exec.agent.cwd, {...selected,action:'test'}]);
});
