export const modernReplies = Object.freeze(['grounded_reply_v2', 'grounded_reply_v3'])

export function exact(item, keys) {
  return item && typeof item === 'object' && !Array.isArray(item) &&
    Object.keys(item).length === keys.length && keys.every(k => Object.hasOwn(item, k))
}
