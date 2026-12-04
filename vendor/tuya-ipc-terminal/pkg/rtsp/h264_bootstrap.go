package rtsp

import (
	"bytes"
	"encoding/base64"
	"fmt"
	"github.com/pion/rtp"
	"sync"
)

// h264Bootstrap gives each new RTSP decoder the actual parameter sets and an
// independently decodable frame. Encoded payloads are never transformed.
type h264Bootstrap struct {
	mu       sync.Mutex
	sps, pps []byte
	ready    map[*RTPClient]bool
}

func (b *h264Bootstrap) packets(client *RTPClient, packet *rtp.Packet) []*rtp.Packet {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.ready == nil {
		b.ready = make(map[*RTPClient]bool)
	}
	nals, valid := h264PacketNALs(packet.Payload)
	if !valid {
		return nil
	}
	idr := false
	for _, nal := range nals {
		if len(nal) == 0 {
			continue
		}
		switch nal[0] & 31 {
		case 7:
			if !bytes.Equal(b.sps, nal) {
				b.sps = append([]byte(nil), nal...)
				b.pps = nil
				clear(b.ready)
			}
		case 8:
			b.pps = append([]byte(nil), nal...)
		case 5:
			idr = true
		case 28:
			idr = len(nal) > 1 && nal[1]&0x80 != 0 && nal[1]&31 == 5
		}
	}
	// A nil client observes codec headers before RTSP SETUP creates viewers.
	if client == nil {
		return nil
	}
	if b.ready[client] {
		return []*rtp.Packet{packet}
	}
	if !idr || len(b.sps) < 4 || len(b.pps) == 0 {
		return nil
	}
	b.ready[client] = true
	sps, pps := packet.Clone(), packet.Clone()
	sps.SequenceNumber = packet.SequenceNumber - 2
	sps.Marker = false
	sps.Payload = append([]byte(nil), b.sps...)
	pps.SequenceNumber = packet.SequenceNumber - 1
	pps.Marker = false
	pps.Payload = append([]byte(nil), b.pps...)
	return []*rtp.Packet{sps, pps, packet}
}

func (b *h264Bootstrap) forget(client *RTPClient) {
	b.mu.Lock()
	delete(b.ready, client)
	b.mu.Unlock()
}
func (b *h264Bootstrap) fmtp() string {
	b.mu.Lock()
	defer b.mu.Unlock()
	if len(b.sps) < 4 || len(b.pps) == 0 {
		return "packetization-mode=1"
	}
	return fmt.Sprintf("packetization-mode=1;profile-level-id=%x;sprop-parameter-sets=%s,%s", b.sps[1:4], base64.StdEncoding.EncodeToString(b.sps), base64.StdEncoding.EncodeToString(b.pps))
}
