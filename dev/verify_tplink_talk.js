// Replicates the homebridge-camera-ffmpeg talkback helpers for cross-checking
// the Python port in custom_components/nativereplaycam/sdk/tplink_talk.py.
//
// Usage: node dev/verify_tplink_talk.js
// Its JSON output must match dev/verify_tplink_talk.py exactly.
const crypto = require('node:crypto')

const md5 = (text) => crypto.createHash('md5').update(text, 'utf8').digest('hex')

const OBSCURE_KEY = 'RDpbLfCPsJZ7fiv'
const OBSCURE_ALPHABET = 'yLwVl0zKqws7LgKPRQ84Mdt708T1qQ3Ha7xv3H7NyU84p21BriUWBU43odz3iP4r'
  + 'BL3cD02KZciXTysVXiV8ngg6vL48rPJyAUw0HurW20xqxv9aYb4M9wK1Ae0wlro5'
  + '10qXeU07kV57fQMc8L6aLgMLwygtc0F10aD0g70TOoouyFhdysuRMO51yY5ZlOZZ'
  + 'LEal1h0t9YQW0Ko7oBwmCAHoic4HYbUyVeU3sfQ1xtXcPcf1aT303wAQhv66qzW'

function obscuredPassword(password) {
  let obscured = ''
  for (let index = 0; index < Math.max(OBSCURE_KEY.length, password.length); index++) {
    const key = index < OBSCURE_KEY.length ? OBSCURE_KEY.charCodeAt(index) : 187
    const char = index < password.length ? password.charCodeAt(index) : 187
    obscured += OBSCURE_ALPHABET[(key ^ char) % OBSCURE_ALPHABET.length]
  }
  return obscured
}

function digestResponse(input) {
  const ha1 = md5(`${input.username}:${input.realm}:${input.password}`)
  const ha2 = md5(`${input.method}:${input.uri}`)
  return input.qop
    ? md5(`${ha1}:${input.nonce}:${input.qop.nc}:${input.qop.cnonce}:auth:${ha2}`)
    : md5(`${ha1}:${input.nonce}:${ha2}`)
}

const TS_PACKET_BYTES = 188
const AUDIO_PID = 0x100
const PMT_PID = 0x1000
const ALAW_STREAM_TYPE = 0x90

function crc32(bytes) {
  let crc = 0xFFFFFFFF
  for (const byte of bytes) {
    crc ^= byte << 24
    for (let bit = 0; bit < 8; bit++) {
      crc = crc & 0x80000000 ? (crc << 1) ^ 0x04C11DB7 : crc << 1
    }
  }
  return crc >>> 0
}

function tablePacket(pid, section) {
  const packet = Buffer.alloc(TS_PACKET_BYTES)
  packet[0] = 0x47
  packet.writeUInt16BE(0x4000 | pid, 1)
  packet[3] = 0x10
  packet[4] = 0
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(section))
  Buffer.concat([section, crc]).copy(packet, 5)
  return packet
}

function sectionHead(tableId, body) {
  const head = Buffer.alloc(3)
  head[0] = tableId
  head.writeUInt16BE(0xB000 | (body + 4), 1)
  return head
}

function programTables() {
  const pat = Buffer.from([0x00, 0x01, 0xC1, 0x00, 0x00, 0x00, 0x01, 0xE0 | (PMT_PID >> 8), PMT_PID & 0xFF])
  const pmt = Buffer.from([0x00, 0x01, 0xC1, 0x00, 0x00, 0xFF, 0xFF, 0xF0, 0x00, ALAW_STREAM_TYPE, 0xE0 | (AUDIO_PID >> 8), AUDIO_PID & 0xFF, 0xF0, 0x00])
  return Buffer.concat([
    tablePacket(0x0000, Buffer.concat([sectionHead(0x00, pat.length), pat])),
    tablePacket(PMT_PID, Buffer.concat([sectionHead(0x02, pmt.length), pmt])),
  ])
}

class TsMuxer {
  constructor() { this.continuity = 0; this.pts = 0 }
  mux(frame, sampleRate = 8000) {
    this.pts = (this.pts + Math.floor(frame.length * 90000 / sampleRate)) >>> 0
    const pts = this.pts
    const length = 3 + 5 + frame.length
    const head = Buffer.from([
      0x00, 0x00, 0x01, 0xC0,
      length > 0xFFFF ? 0 : length >> 8,
      length > 0xFFFF ? 0 : length & 0xFF,
      0x80, 0x80, 0x05,
      0x20 | ((pts >>> 29) & 0x0E) | 1,
      (pts >>> 22) & 0xFF,
      ((pts >>> 14) & 0xFF) | 1,
      (pts >>> 7) & 0xFF,
      ((pts << 1) & 0xFF) | 1,
    ])
    let pes = Buffer.concat([head, frame])
    const packets = []
    for (let first = true; pes.length > 0; first = false) {
      const packet = Buffer.alloc(TS_PACKET_BYTES)
      packet[0] = 0x47
      packet.writeUInt16BE((first ? 0x4000 : 0) | AUDIO_PID, 1)
      const continuity = this.continuity
      this.continuity = (this.continuity + 1) & 0x0F
      if (pes.length < 184) {
        const fill = 184 - 1 - pes.length
        packet[3] = 0x30 | continuity
        packet[4] = fill
        pes.copy(packet, 5 + fill)
        pes = Buffer.alloc(0)
      } else {
        packet[3] = 0x10 | continuity
        pes.copy(packet, 4, 0, 184)
        pes = pes.subarray(184)
      }
      packets.push(packet)
    }
    return Buffer.concat(packets)
  }
}

class RtpPacketizer {
  constructor(options) {
    this.sequence = (options.sequence ?? 0x1234) & 0xFFFF
    this.timestamp = (options.timestamp ?? 0xABCDEF) >>> 0
    this.ssrc = (options.ssrc ?? 0x0BADF00D) >>> 0
    this.payloadType = options.payloadType
  }
  packet(payload) {
    const packet = Buffer.alloc(12 + payload.length)
    packet[0] = 0x80
    packet[1] = this.payloadType & 0x7F
    packet.writeUInt16BE(this.sequence, 2)
    packet.writeUInt32BE(this.timestamp, 4)
    packet.writeUInt32BE(this.ssrc, 8)
    payload.copy(packet, 12)
    this.sequence = (this.sequence + 1) & 0xFFFF
    this.timestamp = (this.timestamp + payload.length) >>> 0
    return packet
  }
}

function interleaved(channel, packet) {
  const header = Buffer.from([0x24, channel & 0xFF, 0, 0])
  header.writeUInt16BE(packet.length, 2)
  return Buffer.concat([header, packet])
}

const out = {}
out.alphabetLen = OBSCURE_ALPHABET.length
out.obscured_empty = obscuredPassword('')
out.obscured_pass = obscuredPassword('admin')
out.obscured_cam = obscuredPassword('Cam3raPass!')
out.obscured_long = obscuredPassword('a-longer-password-here')

out.digest_rfc2617 = digestResponse({ username: 'Mufasa', password: 'Circle Of Life', realm: 'testrealm@host.com', nonce: 'dcd98b7102dd2f0e8b11d0f600bfb0c093', method: 'GET', uri: '/dir/index.html' })
out.digest_rfc2617_qop = digestResponse({ username: 'Mufasa', password: 'Circle Of Life', realm: 'testrealm@host.com', nonce: 'dcd98b7102dd2f0e8b11d0f600bfb0c093', method: 'GET', uri: '/dir/index.html', qop: { nc: '00000001', cnonce: '0a4f113b' } })
out.digest_multitrans = digestResponse({ username: 'admin', password: 'pass', realm: 'TP-LINK IPC', nonce: 'abc123', method: 'MULTITRANS', uri: 'rtsp://192.168.1.20:554/multitrans' })
out.digest_streamd = digestResponse({ username: 'admin', password: obscuredPassword('pass'), realm: 'TP-LINK IPC', nonce: 'abc123', method: 'POST', uri: '/stream', qop: { nc: '00000001', cnonce: 'deadbeef' } })

const tables = programTables()
out.programTablesLen = tables.length
out.programTablesHex = tables.toString('hex')

const muxer = new TsMuxer()
const group1 = muxer.mux(Buffer.alloc(160, 0xD5))
const group2 = muxer.mux(Buffer.alloc(160, 0x00))
out.tsGroup1Len = group1.length
out.tsGroup1Hex = group1.toString('hex')
out.tsGroup2Len = group2.length
out.tsGroup2Hex = group2.toString('hex')
out.tsPtsAfterTwo = muxer.pts

const rtp = new RtpPacketizer({ payloadType: 8, sequence: 1, timestamp: 0, ssrc: 0x0BADF00D })
const rtpPkt = rtp.packet(Buffer.alloc(160, 0xD5))
out.rtpHex = rtpPkt.toString('hex')
out.interleavedHex = interleaved(1, rtpPkt).toString('hex')

console.log(JSON.stringify(out, null, 2))
