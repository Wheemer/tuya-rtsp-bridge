package rtsp

import (
	"context"
	pion "github.com/pion/webrtc/v4"
	"net"
	"os"
	"strings"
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

func TestRepeatedUnconnectedICECleanupDoesNotRetainSockets(t *testing.T) {
	countSockets := func() int {
		entries, err := os.ReadDir("/proc/self/fd")
		if err != nil {
			t.Skip("Linux descriptor accounting required")
		}
		count := 0
		for _, entry := range entries {
			target, _ := os.Readlink("/proc/self/fd/" + entry.Name())
			if strings.HasPrefix(target, "socket:[") {
				count++
			}
		}
		return count
	}
	baseline := countSockets()
	for i := 0; i < 12; i++ {
		settings := pion.SettingEngine{}
		settings.SetNetworkTypes([]pion.NetworkType{pion.NetworkTypeUDP4, pion.NetworkTypeUDP6})
		settings.SetIncludeLoopbackCandidate(true)
		settings.SetIPFilter(func(ip net.IP) bool { return ip.IsLoopback() })
		pc, err := pion.NewAPI(pion.WithSettingEngine(settings)).NewPeerConnection(pion.Configuration{})
		if err != nil {
			t.Fatal(err)
		}
		defer pc.Close()
		if _, err = pc.AddTransceiverFromKind(pion.RTPCodecTypeVideo); err != nil {
			t.Fatal(err)
		}
		complete := pion.GatheringCompletePromise(pc)
		offer, err := pc.CreateOffer(nil)
		if err != nil {
			t.Fatal(err)
		}
		if err = pc.SetLocalDescription(offer); err != nil {
			t.Fatal(err)
		}
		select {
		case <-complete:
		case <-time.After(3 * time.Second):
			t.Fatal("local ICE gathering timed out")
		}
		if countSockets() <= baseline {
			t.Fatal("local ICE test did not allocate sockets; cleanup was not exercised")
		}
		ctx, cancel := context.WithCancel(context.Background())
		wb := &WebRTCBridge{camera: &storage.CameraInfo{DeviceName: "local-test"}, peerConnection: pc, ctx: ctx, cancel: cancel}
		wb.Stop()
		if pc.ConnectionState() != pion.PeerConnectionStateClosed {
			t.Fatal("peer left open after gathering")
		}
	}
	sockets := countSockets()
	t.Logf("12 local IPv4/IPv6 ICE cycles: socket descriptors before=%d after=%d", baseline, sockets)
	if sockets > baseline+2 {
		t.Fatalf("repeated unconnected peers retained sockets: before=%d after=%d", baseline, sockets)
	}
}
