package rtsp

import (
	"errors"
	"net"
	"testing"
	"time"
	"tuya-ipc-terminal/pkg/storage"
)

func TestStaleCleanupPreservesReplacementStream(t *testing.T) {
	server := NewRTSPServer(0, nil)
	old := &CameraStream{}
	replacement := &CameraStream{}
	server.streams["camera-hd"] = replacement
	server.removeStream("camera-hd", old)
	if server.streams["camera-hd"] != replacement {
		t.Fatal("old cleanup deleted replacement stream")
	}
	server.removeStream("camera-hd", replacement)
	if _, exists := server.streams["camera-hd"]; exists {
		t.Fatal("matching cleanup did not remove stream")
	}
}

func TestNewStreamCanEnterStartup(t *testing.T) {
	server := NewRTSPServer(0, nil)
	camera := &storage.CameraInfo{DeviceID: "test", DeviceName: "test"}
	stream, err := server.getOrCreateStream(camera, "hd", &storage.UserSession{})
	if err != nil {
		t.Fatal(err)
	}
	if stream.connecting || stream.active {
		t.Fatal("new stream must not be marked connecting before startStream claims startup")
	}
	stream.connecting = true
	reused, err := server.getOrCreateStream(camera, "hd", &storage.UserSession{})
	if err != nil {
		t.Fatal(err)
	}
	if reused != stream {
		t.Fatal("startup in progress must reuse the existing stream")
	}
}

func TestFailedStreamDisconnectsExistingViewer(t *testing.T) {
	server := NewRTSPServer(0, nil)
	camera := &storage.CameraInfo{DeviceID: "failure", DeviceName: "failure"}
	stream, err := server.getOrCreateStream(camera, "hd", &storage.UserSession{})
	if err != nil {
		t.Fatal(err)
	}
	left, right := net.Pipe()
	defer right.Close()
	stream.clients["viewer"] = &RTSPClient{conn: left}
	stream.active = true
	stream.fail(errors.New("network interrupted"))
	if stream.active || stream.connecting {
		t.Fatal("failed session retained active status")
	}
	_ = right.SetReadDeadline(time.Now().Add(time.Second))
	if _, err = right.Read(make([]byte, 1)); err == nil {
		t.Fatal("viewer was not disconnected for a fresh connection")
	}
}
