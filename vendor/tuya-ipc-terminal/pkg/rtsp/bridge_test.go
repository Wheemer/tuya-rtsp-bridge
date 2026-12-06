package rtsp

import (
	"context"
	pion "github.com/pion/webrtc/v4"
	"testing"
	"time"
	"tuya-ipc-terminal/pkg/storage"
)

func TestSDTransportCompletesStartup(t *testing.T) {
	wb := &WebRTCBridge{resolution: "sd"}
	wb.completeRTPConnection()
	done := make(chan error, 1)
	go func() { done <- wb.waiter.Wait() }()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("SD transport left startup waiting")
	}
}
func TestHEVCWaitsForCodecProbe(t *testing.T) {
	wb := &WebRTCBridge{resolution: "sd", isHEVC: true}
	wb.waiter.Add(1)
	wb.completeRTPConnection()
	done := make(chan error, 1)
	go func() { done <- wb.waiter.Wait() }()
	select {
	case <-done:
		t.Fatal("HEVC completed before codec probe")
	case <-time.After(10 * time.Millisecond):
	}
	wb.waiter.Done(nil)
	<-done
}

// A failed startup never reaches connected=true, but already owns an ICE
// transport. Cleanup must close it; every retry used to leak these sockets.
func TestStopClosesPartiallyStartedPeer(t *testing.T) {
	pc, err := pion.NewPeerConnection(pion.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	wb := &WebRTCBridge{camera: &storage.CameraInfo{DeviceName: "test"}, peerConnection: pc, ctx: ctx, cancel: cancel}
	wb.Stop()
	if pc.ConnectionState() != pion.PeerConnectionStateClosed {
		t.Fatal("partially started peer was left open")
	}
	if ctx.Err() == nil {
		t.Fatal("startup goroutines were not cancelled")
	}
	wb.Stop() // Repeated callbacks/removal must be harmless.
}
func TestStopClosesDisconnectedPeer(t *testing.T) {
	pc, err := pion.NewPeerConnection(pion.Configuration{})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	wb := &WebRTCBridge{camera: &storage.CameraInfo{DeviceName: "test"}, peerConnection: pc, ctx: ctx, cancel: cancel, connected: false}
	wb.Stop()
	if pc.ConnectionState() != pion.PeerConnectionStateClosed {
		t.Fatal("disconnected peer was left open")
	}
}
