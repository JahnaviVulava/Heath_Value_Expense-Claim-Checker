export function createSessionGeneration(): {
  advance(): number
  current(): number
  owns(value: number): boolean
}
