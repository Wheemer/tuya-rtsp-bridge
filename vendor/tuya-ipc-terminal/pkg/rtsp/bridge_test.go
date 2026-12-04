package rtsp

import (
	"testing"
	"time"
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
