# App-local helpers

Load this file when a hit maps to `Assert`, `EnumerationAdaptor`, `LegacyFileUtils` or `LegacyBase64` in [mappings.md](mappings.md). The
classes have no dependency outside the JDK.

Put them in the module that holds the rewritten site, in `<base package>.compat`, where the base package is the
longest package that contains, directly or in a subpackage, every class of that module that calls the helper (if
there is none, the package of one of them). When sites in several given modules need the same helper, each of those
modules gets its own copy. Replace `compat` in the `package` line with that package. Add only the classes that a
rewritten site uses, and keep each class whole. If a class with the same name already exists in that package in any
given module, choose another unused name. List each helper under "Helpers added" in the report. Add no Spring or
plugin annotation; the classes other than `EnumerationAdaptor` hold only static methods, and all compile for Java 8 and later.

## `Assert`

```java
package compat;

/**
 * Replaces the atlassian-user Assert methods with the same signatures. Every failure throws
 * IllegalArgumentException; notNull and isInstanceOf return their argument.
 */
public final class Assert {
    private Assert() {
    }

    public static <T> T notNull(T object, String message) {
        if (object == null) {
            throw new IllegalArgumentException(message);
        }
        return object;
    }

    public static void isTrue(boolean expression, String message) {
        if (!expression) {
            throw new IllegalArgumentException(message);
        }
    }

    public static <T> T isInstanceOf(Class<T> clazz, Object object) {
        if (!clazz.isInstance(object)) {
            throw new IllegalArgumentException(object + " must be an instance of " + clazz);
        }
        return clazz.cast(object);
    }

    public static <T> T isInstanceOf(Class<T> clazz, Object object, String message) {
        if (!clazz.isInstance(object)) {
            throw new IllegalArgumentException(message);
        }
        return clazz.cast(object);
    }
}
```

## `EnumerationAdaptor`

```java
package compat;

import java.util.Enumeration;
import java.util.Iterator;

/**
 * Replaces the atlassian-user EnumerationAdaptor with the same constructor and methods: a null enumeration throws
 * IllegalArgumentException("enumeration"), and remove() throws UnsupportedOperationException.
 */
public class EnumerationAdaptor<T> implements Iterator<T> {
    private final Enumeration<T> enumeration;

    public EnumerationAdaptor(Enumeration<T> enumeration) {
        if (enumeration == null) {
            throw new IllegalArgumentException("enumeration");
        }
        this.enumeration = enumeration;
    }

    public void remove() {
        throw new UnsupportedOperationException();
    }

    public boolean hasNext() {
        return enumeration.hasMoreElements();
    }

    public T next() {
        return enumeration.nextElement();
    }
}
```

## `LegacyFileUtils`

```java
package compat;

import java.io.BufferedWriter;
import java.io.ByteArrayOutputStream;
import java.io.Closeable;
import java.io.File;
import java.io.FileWriter;
import java.io.IOException;
import java.io.InputStream;
import java.io.Writer;
import java.nio.charset.Charset;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Replaces the atlassian-user FileUtils methods that have no supported equivalent.
 */
public final class LegacyFileUtils {
    private static final Logger LOG = Logger.getLogger(LegacyFileUtils.class.getName());

    private LegacyFileUtils() {
    }

    /** Replaces shutdownStream(InputStream) and shutdownStream(OutputStream): ignores null and IOException. */
    public static void closeQuietly(Closeable closeable) {
        if (closeable == null) {
            return;
        }
        try {
            closeable.close();
        } catch (IOException ignored) {
            // same as the old method: a failed close is ignored
        }
    }

    /** Deletes each direct child of directory whose name starts with prefix. Not recursive. */
    public static void deleteFilesBeginningWith(String directory, String prefix) {
        File dir = new File(directory);
        if (!dir.isDirectory()) {
            throw new IllegalArgumentException("directory arg. is not a dir. [" + directory + "]");
        }
        File[] files = dir.listFiles();
        for (File file : files) {
            if (file.getName().startsWith(prefix) && !file.delete()) {
                throw new RuntimeException("Could not delete " + file.getName());
            }
        }
    }

    /**
     * The first argument is the text to write, not a path. Writes with the platform charset through FileWriter,
     * so an unencodable character becomes '?'. The file is deleted when the JVM exits.
     */
    public static File copyIntoTemporaryFile(String content, String prefix) throws IOException {
        File temp = File.createTempFile(prefix, null);
        temp.deleteOnExit();
        try (Writer out = new BufferedWriter(new FileWriter(temp))) {
            out.write(content);
        }
        return temp;
    }

    /**
     * Reads the stream as platform-charset text. Returns null for a null stream or when reading fails; closes the
     * stream only after a successful read.
     */
    public static String getInputStreamTextContent(InputStream is) {
        if (is == null) {
            return null;
        }
        String result = null;
        try {
            ByteArrayOutputStream bytes = new ByteArrayOutputStream(is.available());
            byte[] buffer = new byte[8192];
            for (int n; (n = is.read(buffer)) != -1; ) {
                bytes.write(buffer, 0, n);
            }
            result = new String(bytes.toByteArray(), Charset.defaultCharset());
            is.close();
        } catch (IOException e) {
            LOG.log(Level.SEVERE, "IOException reading stream: " + e, e);
        }
        return result;
    }
}
```

## `LegacyBase64`

```java
package compat;

import java.io.ByteArrayOutputStream;
import java.util.Arrays;
import java.util.Base64;

/**
 * Encodes and decodes Base64 the way the replaced encode(byte[]) and decode(byte[]) did. encode gives the standard
 * encoding and throws IllegalArgumentException for an empty array. decode skips bytes up to ' ' and bytes over 127,
 * the rest must be a multiple of four, and each group of four that ends in '=' closes a part that is decoded on its
 * own, so several padded encodings joined together still decode. Invalid input throws IllegalArgumentException.
 */
public final class LegacyBase64 {
    private LegacyBase64() {
    }

    public static byte[] encode(byte[] data) {
        if (data.length == 0) {
            throw new IllegalArgumentException("output length was not the expected");
        }
        return Base64.getEncoder().encode(data);
    }

    public static byte[] decode(byte[] data) {
        byte[] in = new byte[data.length];
        int n = 0;
        for (byte b : data) {
            if (b > ' ') {
                in[n++] = b;
            }
        }
        if (n % 4 != 0) {
            throw new IllegalArgumentException("Length not a multiple of 4");
        }
        Base64.Decoder decoder = Base64.getDecoder();
        ByteArrayOutputStream out = new ByteArrayOutputStream(n / 4 * 3);
        int start = 0;
        for (int i = 0; i < n; i += 4) {
            if (in[i + 3] == '=' || i + 4 == n) {
                byte[] part = decoder.decode(Arrays.copyOfRange(in, start, i + 4));
                out.write(part, 0, part.length);
                start = i + 4;
            }
        }
        return out.toByteArray();
    }
}
```
