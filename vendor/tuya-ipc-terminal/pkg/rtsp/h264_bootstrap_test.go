package rtsp

import (
	"bytes"
	"github.com/pion/rtp"
	"strings"
	"testing"
)

func bootstrapPacket(seq uint16, payload []byte) *rtp.Packet {
	return &rtp.Packet{Header: rtp.Header{Version: 2, SequenceNumber: seq, Timestamp: 90000, SSRC: 42, PayloadType: 96, Marker: true}, Payload: payload}
}
func TestH264LateViewerReceivesCodecHeadersBeforeKeyframe(t *testing.T) {
	b := &h264Bootstrap{}
	first, late := &RTPClient{}, &RTPClient{}
	if x := b.packets(first, bootstrapPacket(10, []byte{0x41, 1})); len(x) != 0 {
		t.Fatal("inter frame escaped before initialization")
	}
	b.packets(first, bootstrapPacket(11, hdSPS))
	b.packets(first, bootstrapPacket(12, cameraPPS))
	idr := bootstrapPacket(20, []byte{0x65, 1, 2, 3})
	original := idr.Clone()
	packets := b.packets(first, idr)
	if len(packets) != 3 || !bytes.Equal(packets[0].Payload, hdSPS) || !bytes.Equal(packets[1].Payload, cameraPPS) || packets[2] != idr {
		t.Fatal("decoder bootstrap missing or altered encoded video")
	}
	if packets[0].SequenceNumber != 18 || packets[1].SequenceNumber != 19 || !bytes.Equal(idr.Payload, original.Payload) || idr.SequenceNumber != 20 {
		t.Fatal("bad bootstrap sequence or input mutated")
	}
	if x := b.packets(first, bootstrapPacket(21, []byte{0x41, 7})); len(x) != 1 {
		t.Fatal("initialized viewer lost subsequent video")
	}
	if x := b.packets(late, bootstrapPacket(22, []byte{0x41, 8})); len(x) != 0 {
		t.Fatal("late viewer received undecodable video")
	}
	if x := b.packets(late, bootstrapPacket(30, []byte{0x7c, 0x85, 1})); len(x) != 3 {
		t.Fatal("fragmented keyframe did not initialize late viewer")
	}
	if x := b.packets(first, bootstrapPacket(30, []byte{0x7c, 0x85, 1})); len(x) != 1 {
		t.Fatal("existing viewer received duplicate bootstrap")
	}
	if !strings.Contains(b.fmtp(), "profile-level-id=4d0028") || !strings.Contains(b.fmtp(), "sprop-parameter-sets=") {
		t.Fatal("SDP does not reflect actual camera parameters")
	}
	b.forget(first)
	if b.ready[first] {
		t.Fatal("removed viewer retained")
	}
}
func TestH264BootstrapRefreshesChangedParameters(t *testing.T) {
	b := &h264Bootstrap{}
	c := &RTPClient{}
	b.packets(c, bootstrapPacket(1, hdSPS))
	b.packets(c, bootstrapPacket(2, cameraPPS))
	b.packets(c, bootstrapPacket(3, []byte{0x65, 1}))
	b.packets(c, bootstrapPacket(4, sdSPS))
	if x := b.packets(c, bootstrapPacket(5, []byte{0x65, 1})); len(x) != 0 {
		t.Fatal("new SPS reused stale PPS")
	}
	b.packets(c, bootstrapPacket(6, cameraPPS))
	x := b.packets(c, bootstrapPacket(7, []byte{0x65, 1}))
	if len(x) != 3 || !bytes.Equal(x[0].Payload, sdSPS) {
		t.Fatal("new decoder parameters not delivered")
	}
}

// DESCRIBE must have real codec metadata even before any client reaches SETUP.
func TestHeadersAvailableBeforeViewerSetup(t *testing.T) {
	rf := NewRTPForwarder()
	rf.h264Bootstrap = &h264Bootstrap{}
	rf.ForwardVideoPacket(&rtp.Packet{Payload: hdSPS})
	rf.ForwardVideoPacket(&rtp.Packet{Payload: cameraPPS})
	if got := rf.h264Bootstrap.fmtp(); !strings.Contains(got, "sprop-parameter-sets=") || !strings.Contains(got, "profile-level-id=4d0028") {
		t.Fatalf("missing native codec metadata before SETUP: %s", got)
	}
	if len(rf.h264Bootstrap.ready) != 0 {
		t.Fatal("metadata observation must not initialize a viewer")
	}
}
