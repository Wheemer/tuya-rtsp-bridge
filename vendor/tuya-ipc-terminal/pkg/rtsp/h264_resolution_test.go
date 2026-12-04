package rtsp

import (
	"encoding/binary"
	"encoding/hex"
	"testing"
)

// Parameter sets extracted from Jean's actual 1080p and 360p recordings.
var hdSPS = mustHex("274d0028e7403c0113f2e0294141417c0000030004000003007ade40fa01777fff0280")
var sdSPS = mustHex("274d001ee7405017fcb25050505f0000030001000003001eb6803e805ddfffc0a0")
var cameraPPS = mustHex("28ee3c80")

func mustHex(s string) []byte {
	b, err := hex.DecodeString(s)
	if err != nil {
		panic(err)
	}
	return b
}
func stap(nals ...[]byte) []byte {
	out := []byte{24}
	for _, n := range nals {
		out = binary.BigEndian.AppendUint16(out, uint16(len(n)))
		out = append(out, n...)
	}
	return out
}
func TestHDRejectsPreviousSDUntilHDKeyframe(t *testing.T) {
	g := newH264ResolutionGate(1920, 1080)
	for _, p := range [][]byte{sdSPS, cameraPPS, {0x65, 1}, {0x41, 1}} {
		if g.accept(p) {
			t.Fatal("SD startup packet escaped on HD stream")
		}
	}
	if !g.accept(hdSPS) || !g.accept(cameraPPS) {
		t.Fatal("HD parameter sets must reach the decoder")
	}
	if g.ready.Load() || g.accept([]byte{0x41, 1}) {
		t.Fatal("must wait for a complete HD keyframe")
	}
	if !g.accept([]byte{0x65, 1}) || !g.ready.Load() {
		t.Fatal("HD IDR must open gate")
	}
	if !g.accept([]byte{0x41, 1}) {
		t.Fatal("HD P frame was dropped after IDR")
	}
	if g.accept(sdSPS) || g.ready.Load() || g.accept([]byte{0x65, 1}) {
		t.Fatal("mid-stream downgrade escaped")
	}
}
func TestAggregatedParameterSetsAndFragmentedIDR(t *testing.T) {
	g := newH264ResolutionGate(1920, 1080)
	if !g.accept(stap(hdSPS, cameraPPS)) {
		t.Fatal("STAP-A parameter sets rejected")
	}
	if g.accept([]byte{0x7c, 0x45, 1}) {
		t.Fatal("tail fragment cannot start playback")
	}
	if !g.accept([]byte{0x7c, 0x85, 1}) || !g.ready.Load() {
		t.Fatal("IDR start did not open gate")
	}
	if !g.accept([]byte{0x7c, 0x45, 1}) {
		t.Fatal("IDR continuation dropped")
	}
}
func TestSDAndUnspecifiedTargets(t *testing.T) {
	g := newH264ResolutionGate(640, 360)
	if g.accept(hdSPS) {
		t.Fatal("HD startup packet escaped on SD stream")
	}
	if !g.accept(stap(sdSPS, cameraPPS, []byte{0x65, 1})) || !g.ready.Load() {
		t.Fatal("SD keyframe failed")
	}
	if newH264ResolutionGate(0, 0) != nil {
		t.Fatal("unknown geometry must not impose a hardcoded target")
	}
}
func TestMalformedParameterSetsCloseGate(t *testing.T) {
	for _, bad := range [][]byte{{24, 0}, {24, 0, 9, 7}, {7}, {0x7c, 0x87, 1}} {
		g := newH264ResolutionGate(1920, 1080)
		g.accept(hdSPS)
		g.accept([]byte{0x65, 1})
		if g.accept(bad) || g.ready.Load() {
			t.Fatalf("malformed parameter set did not close gate: %x", bad)
		}
	}
}
