package org.example.koteguardfixture;

import android.app.Activity;
import android.os.Bundle;
import android.widget.TextView;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;

public final class Screen extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        String message = "before";
        TextView text = new TextView(this);
        text.setText(message);
        text.setTextSize(32);
        setContentView(text);
        try (FileOutputStream stream = openFileOutput("runtime.txt", MODE_PRIVATE)) {
            stream.write(message.getBytes(StandardCharsets.UTF_8));
        } catch (java.io.IOException error) {
            throw new IllegalStateException(error);
        }
    }
}
