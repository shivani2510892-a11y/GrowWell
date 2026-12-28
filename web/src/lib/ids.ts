import { pbkdf2 } from '@noble/hashes/pbkdf2.js'
import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex, hexToBytes, randomBytes, utf8ToBytes } from '@noble/hashes/utils.js'

/** crypto.randomUUID is missing on plain-HTTP pages, which is how a phone first meets the hub. */
export const newId = () => bytesToHex(randomBytes(16))

export async function checksum(data: Uint8Array<ArrayBuffer>): Promise<string> {
  // crypto.subtle is much faster, but also needs a secure page.
  if (globalThis.crypto?.subtle) return bytesToHex(new Uint8Array(await crypto.subtle.digest('SHA-256', data)))
  return bytesToHex(sha256(data))
}

const derive = (pin: string, salt: string) => bytesToHex(pbkdf2(sha256, utf8ToBytes(pin), hexToBytes(salt), { c: 20_000, dkLen: 32 }))
export function lockPin(pin: string) {
  const salt = newId()
  return { salt, hash: derive(pin, salt) }
}
export const pinMatches = (pin: string, lock: { salt: string; hash: string }) => derive(pin, lock.salt) === lock.hash
