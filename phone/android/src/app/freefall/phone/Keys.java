package app.freefall.phone;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.security.keystore.StrongBoxUnavailableException;
import android.util.Base64;

import java.security.*;
import java.security.spec.ECGenParameterSpec;

/** The unlock key: it never leaves the Keystore and signs only right after the user has authenticated. */
final class Keys {
    private static final String NAME = "freefall-unlock";

    /** A new key pair; returns the public half as base64. Slow, not for the main thread. */
    static String create() throws GeneralSecurityException {
        try {
            return create(true);
        } catch (StrongBoxUnavailableException e) {
            return create(false);
        }
    }

    private static String create(boolean strongBox) throws GeneralSecurityException {
        KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
        g.initialize(new KeyGenParameterSpec.Builder(NAME, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG | KeyProperties.AUTH_DEVICE_CREDENTIAL)
                .setIsStrongBoxBacked(strongBox)
                .build());
        return Base64.encodeToString(g.generateKeyPair().getPublic().getEncoded(), Base64.NO_WRAP);
    }

    /** Null if the key is gone. KeyPermanentlyInvalidatedException if it can no longer be used. */
    static Signature signer() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        PrivateKey key = (PrivateKey) store.getKey(NAME, null);
        if (key == null) return null;
        Signature s = Signature.getInstance("SHA256withECDSA");
        s.initSign(key);
        return s;
    }

    static void delete() {
        try {
            KeyStore store = KeyStore.getInstance("AndroidKeyStore");
            store.load(null);
            store.deleteEntry(NAME);
        } catch (Exception ignored) {
            // the next pairing overwrites it
        }
    }
}
