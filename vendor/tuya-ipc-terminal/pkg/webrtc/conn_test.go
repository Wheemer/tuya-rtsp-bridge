package webrtc

import "testing"

func TestRejectProprietaryCameraTransport(t *testing.T) {
	s := "v=0\r\nm=application 9 tuya 6001\r\na=rtpmap:6001 AES/KCP 3\r\n"
	if validateAnswerTransport(s) == nil {
		t.Fatal("proprietary camera transport accepted")
	}
}
func TestKeepStandardVideoAnswer(t *testing.T) {
	s := "v=0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\na=rtpmap:96 H264/90000\r\n"
	if err := validateAnswerTransport(s); err != nil {
		t.Fatal(err)
	}
}
