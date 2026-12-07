package rtsp

import (
	"testing"
	"tuya-ipc-terminal/pkg/storage"
	"tuya-ipc-terminal/pkg/tuya"
)

func TestReconnectUsesRenewedCredentialsWithoutRestartingEngine(t *testing.T) {
	t.Chdir(t.TempDir())
	manager, err := storage.NewStorageManager()
	if err != nil {
		t.Fatal(err)
	}
	oldData := &tuya.SessionData{LoginResult: &tuya.LoginResult{Uid: "owner", Sid: "old"}}
	if err := manager.SaveUser("us-west", "test@example.invalid", oldData); err != nil {
		t.Fatal(err)
	}
	oldUser, err := manager.GetUser("us-west", "test@example.invalid")
	if err != nil {
		t.Fatal(err)
	}
	bridge := &WebRTCBridge{user: oldUser, storageManager: manager}
	freshData := &tuya.SessionData{LoginResult: &tuya.LoginResult{Uid: "owner", Sid: "new"}}
	if err := manager.SaveUser("us-west", "test@example.invalid", freshData); err != nil {
		t.Fatal(err)
	}
	if err := bridge.refreshUserSession(); err != nil {
		t.Fatal(err)
	}
	if bridge.user.SessionData.LoginResult.Sid != "new" {
		t.Fatal("reconnect retained expired credentials")
	}
	if oldUser.SessionData.LoginResult.Sid != "old" {
		t.Fatal("renewal mutated another running stream's session")
	}
	swapped := &tuya.SessionData{LoginResult: &tuya.LoginResult{Uid: "someone-else", Sid: "unrelated"}}
	if err := manager.SaveUser("us-west", "test@example.invalid", swapped); err != nil {
		t.Fatal(err)
	}
	if err := bridge.refreshUserSession(); err == nil {
		t.Fatal("accepted a different account")
	}
	if bridge.user.SessionData.LoginResult.Sid != "new" {
		t.Fatal("failed reload changed the active session")
	}
}
