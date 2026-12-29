import assert from 'node:assert/strict'
import test from 'node:test'
import {
  arrange, canLink, connect, decode, encode, insert, maxSteps, path, ports,
  remove, step, templates, validate,
} from '../src/agentGraph.ts'

// Keep the pure graph suite independent of the React component and icon imports.
const tools = ['count_weekdays', 'compare_documents', 'compare_sheets']
const blank = () => templates().find(t => t.name === 'Blank workflow').graph
const restore = graph => decode(encode(graph), tools)
const invalid = wire => assert.throws(() => decode(JSON.stringify(wire), tools), /invalid|version/i)
const sameGraph = ({steps, links}, expected) => assert.deepEqual({steps, links}, expected)

test('starter workflows are connected, runnable, separately instantiated and round-trip', () => {
  const examples = templates()
  const fresh = new Set(templates().flatMap(t => t.graph.steps.map(s => s.id)))
  for (const {graph, name} of examples) {
    assert.equal(validate(graph), undefined, name)
    sameGraph(restore(graph), graph)
    assert.ok(graph.steps.every(s => !fresh.has(s.id)), name)
    assert.ok(graph.steps.some(s => s.kind === 'output'), name)
  }
  const meeting = examples.find(t => t.name === 'Meeting follow-up').graph
  const branch = meeting.steps.find(s => s.kind === 'decision')
  const [yes, no] = ports(branch.kind).map(port => path(meeting, branch.id, port))
  assert.notEqual(yes, no)
  assert.equal(path(meeting, yes, 'next'), path(meeting, no, 'next'))
  const supplier = examples.find(t => t.name === 'Supplier review').graph
  assert.deepEqual(supplier.steps.filter(s => s.kind === 'tool').map(s => s.tool),
    ['compare_sheets', 'compare_documents'])
})

test('inserting a decision preserves the successor on both arms and supports a shared tail', () => {
  const original = blank()
  const [input, output] = original.steps
  const decision = step('decision')
  const fork = insert(original, decision, input)
  assert.equal(path(original, input.id, 'next'), output.id)
  assert.equal(path(fork, input.id, 'next'), decision.id)
  for (const port of ['yes', 'no']) assert.equal(path(fork, decision.id, port), output.id)
  const review = step('review')
  const graph = insert(fork, review, decision, 'no')
  assert.equal(path(graph, decision.id, 'yes'), output.id)
  assert.equal(path(graph, decision.id, 'no'), review.id)
  assert.equal(path(graph, review.id, 'next'), output.id)
  assert.equal(validate(graph), undefined)
  const row = s => graph.steps.find(n => n.id === s.id).position.y
  assert.ok(row(output) > row(review) && row(review) > row(decision))
  assert.deepEqual(arrange(graph), graph)
  assert.equal(path(remove(graph, review.id), decision.id, 'no'), output.id)
  assert.equal(validate(remove(graph, decision.id)).id, input.id)
})

test('rewiring replaces only one socket and incomplete drafts cannot run', () => {
  const base = blank()
  const [input, output] = base.steps
  const writer = step('write')
  const graph = insert(base, writer, input)
  const bypass = connect(graph, input.id, 'next', output.id)
  assert.equal(bypass.links.length, 2)
  assert.equal(validate(bypass).id, writer.id)
  const draft = connect(graph, writer.id, 'next', '')
  sameGraph(restore(draft), draft)
  assert.equal(validate(draft).id, writer.id)
  assert.equal(validate(connect(draft, writer.id, 'next', output.id)), undefined)
  assert.equal(validate(remove(graph, input.id)).id, '')
  const decision = step('decision')
  const fork = insert(base, decision, input)
  assert.equal(validate(connect(fork, decision.id, 'no', '')).id, decision.id)
})

test('cycles, including a back edge on the second arm, fail before execution and on load', () => {
  const base = blank()
  const [input] = base.steps
  const decision = step('decision')
  const writer = step('write')
  const graph = insert(insert(base, decision, input), writer, decision, 'no')
  assert.equal(canLink(graph, writer.id, writer.id), false)
  assert.equal(canLink(graph, writer.id, input.id), false)
  assert.equal(canLink(graph, writer.id, decision.id), false)
  const loop = connect(graph, writer.id, 'next', decision.id)
  assert.match(validate(loop).error, /loop/i)
  invalid(JSON.parse(encode(loop)))
})

test('serialized graphs retain instructions and named skills but omit run data and tab-only skills', () => {
  const base = blank()
  const saved = ['superpowers/brainstorming', 'vault/' + 'a'.repeat(32)]
  const writer = step('write', 'Summarize', 'Preserve dates.', {skills:saved})
  const clean = insert(base, writer, base.steps[0])
  const dirty = structuredClone(clean)
  dirty.steps.at(-1).skills.push('tab/' + 'b'.repeat(32))
  dirty.steps[0].position.transient = 'private'
  dirty.steps[0].project = {memory:true}
  dirty.steps[0].call = {files:['private']}
  dirty.links[0].result = 'private'
  dirty.history = ['private']
  assert.equal(encode(dirty), encode(clean))
  const wire = JSON.parse(encode(clean))
  wire.steps[0].call = {files:['private']}
  wire.links[0].approved = true
  sameGraph(decode(JSON.stringify(wire), tools), clean)
})

test('loading enforces step and configuration limits, typed sockets and known tool IDs', () => {
  const base = blank()
  const graph = {...base, steps:[...base.steps, ...Array.from({length:maxSteps - 2}, () => step('write'))]}
  assert.equal(restore(graph).steps.length, maxSteps)
  invalid(JSON.parse(encode(insert(graph, step('write')))))
  const wire = JSON.parse(encode(base))
  const [input, output] = wire.steps
  const [edge] = wire.links
  invalid({...wire, version:999})
  for (const change of [
    {kind:'unknown'}, {kind:'start'}, {id:input.id}, {title:'x'.repeat(61)}, {prompt:'x'.repeat(4001)},
    {skills:['tab/' + 'c'.repeat(32)]}, {skills:['a','b','c','d'].map(s => 'superpowers/' + s)},
    {tool:'unapproved_tool'}, {position:{x:1e6 + 1,y:0}}, {position:{x:null,y:0}},
  ]) invalid({...wire, steps:[input, {...output, ...change}]})
  for (const change of [{from:'missing'}, {to:'missing'}, {from:output.id}, {port:'no'}]) {
    invalid({...wire, links:[{...edge, ...change}]})
  }
  invalid({...wire, links:[edge, edge]})
})

test('supplier review skips terms on the No arm without hiding that connection behind a node', () => {
  const {graph}=templates().find(t=>t.name==='Supplier review')
  const decision=graph.steps.find(n=>n.kind==='decision')
  const terms=graph.steps.find(n=>n.tool==='compare_documents')
  const writer=graph.steps.find(n=>n.kind==='write')
  assert.equal(decision.rule,'above')
  assert.equal(decision.prompt,'500')
  assert.equal(path(graph,decision.id,'yes'),terms.id)
  assert.equal(path(graph,decision.id,'no'),writer.id)
  assert.equal(path(graph,terms.id,'next'),writer.id)
  assert.ok(terms.position.x < writer.position.x - 125)
})

test('only supported document tools can bind the incoming text as their source', () => {
  const base=blank()
  const tool=step('tool','Passage check','',{tool:'find_passages',incoming:true})
  const graph=insert(base,tool,base.steps[0])
  const restored=decode(encode(graph),[...tools,'find_passages'])
  assert.equal(restored.steps.find(n=>n.id===tool.id).incoming,true)
  const wire=JSON.parse(encode(graph))
  wire.steps.at(-1).tool='count_weekdays'
  invalid(wire)
})
