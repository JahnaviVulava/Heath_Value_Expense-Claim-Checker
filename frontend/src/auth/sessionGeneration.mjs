export function createSessionGeneration() {
  let generation = 0
  return {
    advance() { generation += 1; return generation },
    current() { return generation },
    owns(value) { return value === generation },
  }
}
