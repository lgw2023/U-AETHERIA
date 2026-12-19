export function exact(item, keys) {
  return item && typeof item === 'object' && !Array.isArray(item) &&
    Object.keys(item).length === keys.length && keys.every(k => Object.hasOwn(item, k))
}
