package app.freefall.phone;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;

/** Lets the app that the user shares with read one received file. Not exported: access is by grant only. */
public class Shared extends ContentProvider {
    static Uri uri(File file, String mime) {
        return new Uri.Builder().scheme("content").authority("app.freefall.phone.files")
                .appendPath(file.getParentFile().getName()).appendPath(file.getName())
                .appendQueryParameter("type", mime).build();
    }

    private File file(Uri uri) throws FileNotFoundException {
        try {
            File root = new File(getContext().getCacheDir(), "rx").getCanonicalFile();
            File f = new File(root, String.valueOf(uri.getPath())).getCanonicalFile();
            if (f.getPath().startsWith(root.getPath() + File.separator) && f.isFile()) return f;
        } catch (IOException ignored) {
            // not found
        }
        throw new FileNotFoundException();
    }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException("read only");
        return ParcelFileDescriptor.open(file(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) {
        if (projection == null) projection = new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        MatrixCursor c = new MatrixCursor(projection);
        try {
            File f = file(uri);
            Object[] row = new Object[projection.length];
            for (int i = 0; i < row.length; i++) {
                if (OpenableColumns.DISPLAY_NAME.equals(projection[i])) row[i] = f.getName();
                if (OpenableColumns.SIZE.equals(projection[i])) row[i] = f.length();
            }
            c.addRow(row);
        } catch (FileNotFoundException ignored) {
            // an empty result
        }
        return c;
    }

    @Override public boolean onCreate() { return true; }
    @Override public String getType(Uri uri) { return uri.getQueryParameter("type"); }
    @Override public Uri insert(Uri uri, ContentValues values) { return null; }
    @Override public int update(Uri uri, ContentValues v, String s, String[] a) { return 0; }
    @Override public int delete(Uri uri, String s, String[] a) { return 0; }
}
