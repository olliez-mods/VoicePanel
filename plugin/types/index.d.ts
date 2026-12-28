export type Line = { who: 'voice' | 'you' | 'task' | 'side' | 'command'; text: string }
export type Activity = 'starting' | 'idle' | 'thinking' | 'speaking' | 'listening' | 'stopped' | 'away'

declare module 'claude-code' {
  interface PluginState {
    'voice-panel': { lines: Shaped<Line[]>; activity: Activity; isOn: boolean; isMuted: boolean; wakePhrase: string }
  }
}
