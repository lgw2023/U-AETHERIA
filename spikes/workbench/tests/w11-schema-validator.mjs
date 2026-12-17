/*
 * W11 离线 JSON Schema 校验器（无第三方依赖）：
 * 仅实现本仓 W11 Schema 使用的 Draft 2020-12 子集，用于自动化回归实际校验
 * 计划、回执、归档、清单、对比及嵌套字段白名单，而不是只检查 schema 文本/文件存在。
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CACHE = new Map();

export function loadW11Schema(name) {
  if (CACHE.has(name)) return CACHE.get(name);
  const file = path.join(ROOT, 'schema', name.endsWith('.json') ? name : name + '.schema.json');
  const schema = JSON.parse(fs.readFileSync(file, 'utf8'));
  CACHE.set(name, schema);
  return schema;
}

function jsonEqual(a, b) {
  if (a === b) return true;
  if (a === null || b === null) return false;
  if (typeof a !== typeof b) return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i += 1) if (!jsonEqual(a[i], b[i])) return false;
    return true;
  }
  if (typeof a === 'object') {
    const ka = Object.keys(a).sort();
    const kb = Object.keys(b).sort();
    if (ka.length !== kb.length) return false;
    for (let i = 0; i < ka.length; i += 1) if (ka[i] !== kb[i] || !jsonEqual(a[ka[i]], b[kb[i]])) return false;
    return true;
  }
  return false;
}

function typeOf(value) {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  if (typeof value === 'number') return Number.isInteger(value) ? 'integer' : 'number';
  return typeof value;
}
function matchesType(value, expected) {
  const actual = typeOf(value);
  if (expected === 'number') return actual === 'number' || actual === 'integer';
  return actual === expected;
}

function resolvePointer(root, ref) {
  if (typeof ref !== 'string' || !ref.startsWith('#/')) throw new Error('unsupported-$ref:' + ref);
  let node = root;
  for (const raw of ref.slice(2).split('/')) {
    const seg = raw.replace(/~1/g, '/').replace(/~0/g, '~');
    if (!node || typeof node !== 'object' || !Object.prototype.hasOwnProperty.call(node, seg)) throw new Error('unresolved-$ref:' + ref);
    node = node[seg];
  }
  return node;
}

function validateNode(schema, value, root, loc, errors) {
  if (schema === true) return;
  if (schema === false) { errors.push(loc + ': schema false'); return; }
  if (!schema || typeof schema !== 'object') { errors.push(loc + ': invalid schema'); return; }
  if (schema.$ref) {
    let target;
    try { target = resolvePointer(root, schema.$ref); } catch (error) { errors.push(loc + ': ' + error.message); return; }
    validateNode(target, value, root, loc, errors);
  }
  if (schema.type !== undefined) {
    const types = Array.isArray(schema.type) ? schema.type : [schema.type];
    if (!types.some((t) => matchesType(value, t))) { errors.push(loc + ': type expected ' + types.join('|') + ' got ' + typeOf(value)); return; }
  }
  if (Object.prototype.hasOwnProperty.call(schema, 'const') && !jsonEqual(value, schema.const)) {
    errors.push(loc + ': const mismatch'); return;
  }
  if (Array.isArray(schema.enum) && !schema.enum.some((x) => jsonEqual(value, x))) {
    errors.push(loc + ': enum mismatch'); return;
  }
  if (typeof value === 'string') {
    const len = Array.from(value).length;
    if (schema.minLength !== undefined && len < schema.minLength) errors.push(loc + ': minLength');
    if (schema.maxLength !== undefined && len > schema.maxLength) errors.push(loc + ': maxLength');
    if (schema.pattern !== undefined) {
      const re = new RegExp(schema.pattern);
      if (!re.test(value)) errors.push(loc + ': pattern ' + schema.pattern);
    }
  }
  if (typeof value === 'number') {
    if (schema.minimum !== undefined && value < schema.minimum) errors.push(loc + ': minimum');
    if (schema.maximum !== undefined && value > schema.maximum) errors.push(loc + ': maximum');
  }
  if (Array.isArray(value)) {
    if (schema.minItems !== undefined && value.length < schema.minItems) errors.push(loc + ': minItems');
    if (schema.maxItems !== undefined && value.length > schema.maxItems) errors.push(loc + ': maxItems');
    if (schema.uniqueItems === true) {
      for (let i = 0; i < value.length; i += 1) for (let j = i + 1; j < value.length; j += 1) {
        if (jsonEqual(value[i], value[j])) { errors.push(loc + ': uniqueItems'); i = value.length; break; }
      }
    }
    if (schema.items && typeof schema.items === 'object') {
      for (let i = 0; i < value.length; i += 1) validateNode(schema.items, value[i], root, loc + '[' + i + ']', errors);
    }
  }
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    if (Array.isArray(schema.required)) {
      for (const key of schema.required) if (!Object.prototype.hasOwnProperty.call(value, key)) errors.push(loc + ': missing ' + key);
    }
    const props = schema.properties && typeof schema.properties === 'object' ? schema.properties : {};
    if (schema.propertyNames && typeof schema.propertyNames === 'object') {
      for (const key of Object.keys(value)) validateNode(schema.propertyNames, key, root, loc + '.' + key + '(key)', errors);
    }
    for (const key of Object.keys(value)) {
      if (Object.prototype.hasOwnProperty.call(props, key)) {
        validateNode(props[key], value[key], root, loc + '.' + key, errors);
      } else if (schema.additionalProperties === false) {
        errors.push(loc + ': unknown property ' + key);
      } else if (schema.additionalProperties && typeof schema.additionalProperties === 'object') {
        validateNode(schema.additionalProperties, value[key], root, loc + '.' + key, errors);
      }
    }
  }
  if (Array.isArray(schema.allOf)) for (const sub of schema.allOf) validateNode(sub, value, root, loc, errors);
  if (Array.isArray(schema.anyOf)) {
    const ok = schema.anyOf.some((sub) => { const subErrors = []; validateNode(sub, value, root, loc, subErrors); return subErrors.length === 0; });
    if (!ok) errors.push(loc + ': anyOf');
  }
  if (Array.isArray(schema.oneOf)) {
    const matches = schema.oneOf.filter((sub) => { const subErrors = []; validateNode(sub, value, root, loc, subErrors); return subErrors.length === 0; }).length;
    if (matches !== 1) errors.push(loc + ': oneOf expected 1 got ' + matches);
  }
  if (schema.not && typeof schema.not === 'object') {
    const subErrors = []; validateNode(schema.not, value, root, loc, subErrors);
    if (subErrors.length === 0) errors.push(loc + ': not');
  }
  if (schema.if && typeof schema.if === 'object') {
    const subErrors = []; validateNode(schema.if, value, root, loc, subErrors);
    if (subErrors.length === 0) { if (schema.then) validateNode(schema.then, value, root, loc, errors); }
    else if (schema.else) validateNode(schema.else, value, root, loc, errors);
  }
}

export function getSchemaErrors(schemaName, instance) {
  const schema = loadW11Schema(schemaName);
  const errors = [];
  validateNode(schema, instance, schema, '$', errors);
  return errors;
}

export function assertSchemaValid(schemaName, instance, label = '') {
  const errors = getSchemaErrors(schemaName, instance);
  if (errors.length) throw new Error('W11 schema validation failed (' + (label || schemaName) + '): ' + errors.slice(0, 12).join(' | '));
  return true;
}

export function assertSchemaInvalid(schemaName, instance, label = '') {
  const errors = getSchemaErrors(schemaName, instance);
  if (!errors.length) throw new Error('W11 schema unexpectedly accepted invalid data (' + (label || schemaName) + ')');
  return errors;
}
