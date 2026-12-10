import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  $incognitoSessionIds,
  $newChatIncognito,
  endIncognito,
  type IncognitoChat,
  markIncognitoSession,
  registerIncognitoPurger
} from '@/store/session'

// Incognito is a window mode: on, every new chat is incognito; turning it off (or the main window closing,
// which calls endIncognito too) deletes the incognito chats this window created, once each.
describe('incognito mode', () => {
  afterEach(() => {
    $newChatIncognito.set(false)
    $incognitoSessionIds.set(new Set())
  })

  it('turning it off deletes every incognito chat, once, with the runtime to stop', async () => {
    const purge = vi.fn(async (_chats: IncognitoChat[]): Promise<string[]> => [])
    const unregister = registerIncognitoPurger(purge)

    $newChatIncognito.set(true)
    markIncognitoSession('rt-1', 'stored-1')
    markIncognitoSession('rt-2', 'stored-2')
    expect([...$incognitoSessionIds.get()].sort()).toEqual(['rt-1', 'rt-2', 'stored-1', 'stored-2'])

    await endIncognito()
    expect($newChatIncognito.get()).toBe(false)
    expect(purge).toHaveBeenCalledTimes(1)
    expect(purge.mock.calls[0][0]).toEqual([
      { storedId: 'stored-1', runtimeId: 'rt-1' },
      { storedId: 'stored-2', runtimeId: 'rt-2' }
    ])

    await endIncognito()
    expect(purge).toHaveBeenCalledTimes(1)
    unregister()
  })

  it('turns the mode off even with no chat to delete', async () => {
    const purge = vi.fn(async (_chats: IncognitoChat[]): Promise<string[]> => [])
    const unregister = registerIncognitoPurger(purge)

    $newChatIncognito.set(true)
    await endIncognito()
    expect($newChatIncognito.get()).toBe(false)
    expect(purge).not.toHaveBeenCalled()
    unregister()
  })

  it('keeps a chat whose delete was refused for the next end', async () => {
    const purge = vi
      .fn(async (_chats: IncognitoChat[]): Promise<string[]> => [])
      .mockResolvedValueOnce(['stored-busy'])
    const unregister = registerIncognitoPurger(purge)

    markIncognitoSession('rt-busy', 'stored-busy')
    markIncognitoSession('rt-done', 'stored-done')
    await endIncognito()
    await endIncognito()
    expect(purge).toHaveBeenCalledTimes(2)
    expect(purge.mock.calls[1][0]).toEqual([{ storedId: 'stored-busy', runtimeId: 'rt-busy' }])

    await endIncognito()
    expect(purge).toHaveBeenCalledTimes(2)
    unregister()
  })
})
