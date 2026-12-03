// Exercise the actual routing callbacks with mocked HISE objects. This checks
// behaviour, not HISE compilation or audio. Only language syntax is translated.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, 'oi grandad/Scripts', file), 'utf8');
const ui = read('ScriptProcessors/oigrandad/ui.js');

function extract(text, name) {
    const start = text.indexOf(`function ${name}(`);
    assert(start >= 0, `Missing function ${name}`);
    const brace = text.indexOf('{', start);
    let depth = 1;
    let end = brace + 1;
    for (; depth && end < text.length; end++) {
        if (text[end] === '{') depth++;
        if (text[end] === '}') depth--;
    }
    assert.equal(depth, 0);
    return text.slice(start, end);
}

function translate(text) {
    return text.replace(/\bconst var\b/g, 'var')
        .replace(/\breg\b/g, 'var')
        .replace(/\binline function\b/g, 'function')
        .replace(/\blocal\b/g, 'var')
        .replace(/for\s*\(\s*(\w+)\s+in\s+(\w+)\s*\)/g, 'for (const $1 of $2)');
}

function harness() {
    const controls = new Map();
    const component = id => {
        if (!controls.has(id)) controls.set(id, {
            value: 0, getValue() { return this.value; },
            setValue(value) { this.value = value; },
            setLocalLookAndFeel() {}, showControl() {}, changed() {},
        });
        return controls.get(id);
    };
    const modules = new Map();
    const module = id => {
        if (!modules.has(id)) modules.set(id, {
            channelNumber: 0, channel: 0, bypassed: true,
            setAttribute(index, value) { if (index === this.channelNumber) this.channel = value; },
            setBypassed(value) { this.bypassed = !!value; },
        });
        return modules.get(id);
    };
    const event = { id: 0, channel: 1, cc: 0, ignored: false };
    let panicCount = 0;
    const sandbox = {
        Content: { getComponent: component },
        Synth: { getMidiProcessor: module },
        Engine: { allNotesOff() { panicCount++; } },
        Message: {
            getEventId: () => event.id,
            setChannel: channel => { event.channel = channel; },
            getControllerNumber: () => event.cc,
            ignoreEvent: ignored => { event.ignored = ignored; },
        },
        LAF_Button: {},
    };
    const ctx = vm.createContext(sandbox);
    vm.runInContext('Array.prototype.reserve = function() {};', ctx);
    let rr = read('RR.js');
    const namespaceStart = rr.indexOf('{', rr.indexOf('namespace EventIdStack'));
    const namespaceEnd = rr.indexOf('// We need to store');
    rr = 'var EventIdStack = (() => {' + rr.slice(namespaceStart + 1, namespaceEnd).replace(/}\s*$/, '') +
        '\nreturn {init, push, pop, clear}; })();\n' + rr.slice(namespaceEnd);
    vm.runInContext(translate(rr), ctx);
    const laf = read('KnobLAF.js');
    vm.runInContext(translate(laf.slice(laf.indexOf('const var RrLeds'), laf.indexOf('const var RecEnableLaf'))), ctx);
    const filterStart = ui.indexOf('const var Filter1 =');
    const filterEnd = ui.indexOf('const var LedPanel =', filterStart);
    vm.runInContext(translate(ui.slice(filterStart, filterEnd)), ctx);
    for (const id of ['Playback', 'VoiceNumber', 'Hold', 'VOICE0', 'VOICE1', 'VOICE2', 'VOICE3', 'LedPanel', 'XFcont'])
        ctx[id] = component(id);
    for (const id of ['xf1', 'xf2', 'xf3', 'xf4', 'xfade', 'gran', 'gran1', 'gran2', 'gran3'])
        ctx[id] = module(id);
    for (const name of ['showRoundRobinVoice', 'resetRoundRobin', 'onVoiceNumberControl', 'onPlaybackControl',
                        'onNoteOn', 'onNoteOff', 'onController'])
        vm.runInContext(translate(extract(ui, name)), ctx);
    function setMode(mode) {
        component('Playback').value = mode;
        ctx.onPlaybackControl(component('Playback'), mode);
    }
    function setVoices(count) {
        component('VoiceNumber').value = count;
        ctx.onVoiceNumberControl(component('VoiceNumber'), count);
    }
    function send(callback, id, channel = 12, cc = 0) {
        Object.assign(event, { id, channel, cc, ignored: false });
        ctx[callback]();
        return { ...event };
    }
    function recipients(result) {
        return [1, 2, 3, 4].filter(v => {
            const voice = module(['gran', 'gran1', 'gran2', 'gran3'][v - 1]);
            const filter = module(`Filter${v}`);
            return !result.ignored && !voice.bypassed && (filter.bypassed || filter.channel === result.channel);
        });
    }
    return { ctx, controls, modules, send, setMode, setVoices, recipients, panicCount: () => panicCount };
}

for (const voices of [1, 2, 3, 4]) {
    const h = harness(); h.setMode(2); h.setVoices(voices);
    const on = [];
    for (let id = 1; id <= 12; id++) {
        const e = h.send('onNoteOn', id);
        const expected = (id - 1) % voices + 1;
        assert.deepEqual(h.recipients(e), [expected]);
        assert.deepEqual([0, 1, 2, 3].map(i => +h.controls.get(`RrLed${i}`).value),
                         [1, 2, 3, 4].map(i => +(i === expected)));
        on.push(e);
    }
    // Overlapping notes released in another order must release their own voice.
    for (const e of on.reverse()) {
        const off = h.send('onNoteOff', e.id);
        assert.equal(off.channel, e.channel);
        assert.deepEqual(h.recipients(off), [e.channel]);
    }
}

for (const mode of [1, 3]) {
    const h = harness(); h.setVoices(4); h.setMode(mode);
    for (let id = 1; id <= 150; id++) {
        assert.equal(h.send('onNoteOn', id, 10).channel, 10);
        assert.equal(h.send('onNoteOff', id, 10).channel, 10);
    }
    assert.equal(h.ctx.rrIndex, 0);
}

{
    const h = harness(); h.setVoices(4); h.setMode(2);
    for (let id = 1; id <= 128; id++) assert.equal(h.send('onNoteOn', id).ignored, false);
    assert.equal(h.send('onNoteOn', 129).ignored, true);
    assert.equal(h.send('onNoteOff', 128).channel, 4);
    assert.equal(h.send('onNoteOn', 130).ignored, false);
    assert.equal(h.send('onNoteOff', 9999, 11).channel, 11);
    for (const cc of [120, 123]) {
        h.send('onController', 0, 1, cc);
        assert.equal(h.send('onNoteOn', 1000 + cc).channel, 1);
    }
    const before = h.panicCount();
    h.setVoices(2);
    assert(h.panicCount() > before);
    assert.equal(h.send('onNoteOn', 2000).channel, 1);
    h.setMode(1);
    assert.equal(h.send('onNoteOff', 2000, 15).channel, 15);
    assert.equal(h.send('onNoteOn', 2001, 15).channel, 15);
}

console.log('Round robin checks passed: 1–4 voices, channel filters, LEDs, overlapping note-offs, mode changes, panic and overflow.');
