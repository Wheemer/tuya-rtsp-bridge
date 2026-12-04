package rtsp

import (
	"encoding/binary"
	"sync/atomic"

	"github.com/bluenviron/mediacommon/v2/pkg/codecs/h264"
)

// h264ResolutionGate prevents startup or reconnect frames from a camera's
// previous clarity setting from escaping on a stream with a different target.
// Only the video-reader goroutine mutates geometry; audio reads ready atomically.
type h264ResolutionGate struct {
	width, height                 int
	observedWidth, observedHeight int
	geometryOK                    bool
	ready                         atomic.Bool
}

func newH264ResolutionGate(width, height int) *h264ResolutionGate {
	if width <= 0 || height <= 0 {
		return nil
	}
	return &h264ResolutionGate{width: width, height: height}
}

func (g *h264ResolutionGate) accept(payload []byte) bool {
	if len(payload) == 0 {
		return false
	}
	nals, ok := h264PacketNALs(payload)
	if !ok {
		g.geometryOK = false
		g.ready.Store(false)
		return false
	}
	metadata, idr := false, false
	for _, nal := range nals {
		if len(nal) == 0 {
			return false
		}
		switch nal[0] & 31 {
		case 7:
			metadata = true
			var sps h264.SPS
			if err := sps.Unmarshal(nal); err != nil {
				g.geometryOK = false
				g.ready.Store(false)
				return false
			}
			g.observedWidth, g.observedHeight = sps.Width(), sps.Height()
			matches := g.observedWidth == g.width && g.observedHeight == g.height
			// A new parameter set needs an independently decodable frame, even if
			// its dimensions have not changed (for example after a camera restart).
			g.geometryOK = matches
			g.ready.Store(false)
		case 8:
			metadata = true
		case 5:
			idr = true
		case 28:
			// Only the first fragment can open an IDR. Later fragments cannot
			// accidentally resume a partial frame after a resolution change.
			if len(nal) >= 2 && nal[1]&0x80 != 0 && nal[1]&31 == 5 {
				idr = true
			}
		}
	}
	if !g.geometryOK {
		return false
	}
	if idr {
		g.ready.Store(true)
	}
	return metadata || g.ready.Load()
}

// Parameter sets are normally single NALs or aggregated in STAP-A. Fragmented
// SPS/PPS are rejected until a complete parameter set is advertised; video
// fragmentation itself is passed without rebuilding or renumbering RTP.
func h264PacketNALs(payload []byte) ([][]byte, bool) {
	if len(payload) == 0 {
		return nil, false
	}
	switch payload[0] & 31 {
	case 24:
		var out [][]byte
		for pos := 1; pos < len(payload); {
			if pos+2 > len(payload) {
				return nil, false
			}
			n := int(binary.BigEndian.Uint16(payload[pos : pos+2]))
			pos += 2
			if n == 0 || pos+n > len(payload) {
				return nil, false
			}
			out = append(out, payload[pos:pos+n])
			pos += n
		}
		return out, len(out) > 0
	case 28:
		if len(payload) < 2 {
			return nil, false
		}
		typ := payload[1] & 31
		if typ == 7 || typ == 8 {
			return nil, false
		}
	}
	return [][]byte{payload}, true
}
