// A fixed template inside the signer. No IPC path accepts DER to sign.
package main

/*
#include <stdint.h>
*/
import "C"
import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/asn1"
	"encoding/hex"
	"math/big"
	"time"
	"unsafe"
)

func point(data []byte) *ecdsa.PublicKey {
	x, y := elliptic.Unmarshal(elliptic.P256(), data)
	if x == nil {
		return nil
	}
	return &ecdsa.PublicKey{Curve: elliptic.P256(), X: x, Y: y}
}

//export templateTBS
func templateTBS(root, leaf *C.char, kind C.int, dst *C.char) C.int {
	r := point(C.GoBytes(unsafe.Pointer(root), 65))
	l := point(C.GoBytes(unsafe.Pointer(leaf), 65))
	if r == nil || l == nil || kind < 0 || kind > 2 {
		return 0
	}
	pub, _ := x509.MarshalPKIXPublicKey(r)
	fingerprint := sha256.Sum256(pub)
	name := "c2-" + hex.EncodeToString(fingerprint[:12])
	now := time.Now().UTC().Truncate(time.Second)
	serial, err := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 159))
	if err != nil || serial.Sign() == 0 {
		return 0
	}
	issuer := &x509.Certificate{Subject: pkix.Name{CommonName: name}}
	t := &x509.Certificate{SerialNumber: serial, Subject: issuer.Subject, NotBefore: now.Add(-time.Minute), NotAfter: now.Add(time.Hour), BasicConstraintsValid: true, SignatureAlgorithm: x509.ECDSAWithSHA256, KeyUsage: x509.KeyUsageDigitalSignature}
	switch kind {
	case 0:
		t.IsCA = true
		t.MaxPathLenZero = true
		t.KeyUsage = x509.KeyUsageCertSign
		t.NotAfter = now.Add(24 * time.Hour)
		l = r
	case 1:
		t.Subject = pkix.Name{CommonName: name + ".local"}
		t.DNSNames = []string{name + ".local"}
		t.ExtKeyUsage = []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}
	case 2:
		fp := sha256.Sum256(C.GoBytes(unsafe.Pointer(leaf), 65))
		t.Subject = pkix.Name{CommonName: "installation-" + hex.EncodeToString(fp[:12])}
		t.ExtKeyUsage = []x509.ExtKeyUsage{x509.ExtKeyUsageClientAuth}
	}
	// Go's builder sets both AlgorithmIdentifiers. Only the TBS is retained.
	temp, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return 0
	}
	der, err := x509.CreateCertificate(rand.Reader, t, issuer, l, temp)
	if err != nil {
		return 0
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil || len(cert.RawTBSCertificate) > 2048 {
		return 0
	}
	return C.int(copy(unsafe.Slice((*byte)(unsafe.Pointer(dst)), 2048), cert.RawTBSCertificate))
}

//export assembleCertificate
func assembleCertificate(tbs *C.char, n C.int, sig *C.char, m C.int, dst *C.char) C.int {
	if n < 1 || n > 2048 || m < 1 || m > 80 {
		return 0
	}
	der, err := asn1.Marshal(struct {
		TBS       asn1.RawValue
		Algorithm pkix.AlgorithmIdentifier
		Signature asn1.BitString
	}{
		asn1.RawValue{FullBytes: C.GoBytes(unsafe.Pointer(tbs), n)}, pkix.AlgorithmIdentifier{Algorithm: asn1.ObjectIdentifier{1, 2, 840, 10045, 4, 3, 2}}, asn1.BitString{Bytes: C.GoBytes(unsafe.Pointer(sig), m), BitLength: int(m) * 8}})
	if err != nil || len(der) > 3072 {
		return 0
	}
	return C.int(copy(unsafe.Slice((*byte)(unsafe.Pointer(dst)), 3072), der))
}
func main() {}
