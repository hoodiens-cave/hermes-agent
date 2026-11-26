import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  $incognitoSessionIds,
  $newChatIncognito,
  endIncognito,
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

  it('turning it off deletes every incognito chat by stored id, once', async () => {
    const purge = vi.fn(async (_ids: string[]) => undefined)
    const unregister = registerIncognitoPurger(purge)

    $newChatIncognito.set(true)
    markIncognitoSession('rt-1', 'stored-1')
    markIncognitoSession('rt-2', 'stored-2')
    expect([...$incognitoSessionIds.get()].sort()).toEqual(['rt-1', 'rt-2', 'stored-1', 'stored-2'])

    await endIncognito()
    expect($newChatIncognito.get()).toBe(false)
    expect(purge).toHaveBeenCalledTimes(1)
    expect(purge.mock.calls[0][0].sort()).toEqual(['stored-1', 'stored-2'])

    await endIncognito()
    expect(purge).toHaveBeenCalledTimes(1)
    unregister()
  })

  it('turns the mode off even with no chat to delete', async () => {
    const purge = vi.fn(async (_ids: string[]) => undefined)
    const unregister = registerIncognitoPurger(purge)

    $newChatIncognito.set(true)
    await endIncognito()
    expect($newChatIncognito.get()).toBe(false)
    expect(purge).not.toHaveBeenCalled()
    unregister()
  })
})
