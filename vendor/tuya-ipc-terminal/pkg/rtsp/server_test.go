package rtsp

import (
	"testing"
	"tuya-ipc-terminal/pkg/storage"
)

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
