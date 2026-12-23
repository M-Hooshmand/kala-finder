package ir.haiocloud.gheymatyab

import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.TimeUnit

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            GheymatYabTheme { GheymatYabApp() }
        }
    }
}

private val KalaColors = darkColorScheme(
    primary = Color(0xFF6EE7B7),
    onPrimary = Color(0xFF002117),
    secondary = Color(0xFF93C5FD),
    background = Color(0xFF0B1220),
    surface = Color(0xFF111827),
    surfaceVariant = Color(0xFF1F2937),
    onSurface = Color(0xFFF3F4F6),
    onSurfaceVariant = Color(0xFFD1D5DB),
    error = Color(0xFFFCA5A5)
)

@Composable
fun GheymatYabTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = KalaColors, content = content)
}

data class Offer(
    val source: String,
    val title: String,
    val price: String,
    val url: String,
    val snippet: String,
    val imageUrl: String,
    val fetchedAt: String
)

data class SearchResult(
    val productName: String?,
    val needClarification: Boolean,
    val notes: List<String>,
    val warnings: List<String>,
    val offers: List<Offer>,
    val images: List<String>,
    val elapsedMs: Long
)

private fun stringList(root: JSONObject, key: String): List<String> {
    val arr = root.optJSONArray(key) ?: return emptyList()
    val out = ArrayList<String>()
    for (i in 0 until arr.length()) {
        val v = arr.optString(i, "")
        if (v.isNotBlank()) out.add(v)
    }
    return out
}

private fun parseResult(body: String): SearchResult {
    val root = JSONObject(body)
    val prod = root.optJSONObject("product")
    val productName = prod?.optString("name", "")?.takeIf { it.isNotBlank() && it != "null" }
    val offersJson = root.optJSONArray("offers") ?: JSONArray()
    val offers = ArrayList<Offer>()
    for (i in 0 until offersJson.length()) {
        val o = offersJson.optJSONObject(i) ?: continue
        var price = o.optString("price_text", "")
        if (price.isBlank()) {
            val p = o.optLong("price_toman", 0L)
            if (p > 0L) price = String.format("%,d تومان", p)
        }
        offers.add(
            Offer(
                source = o.optString("source", ""),
                title = o.optString("title", ""),
                price = price,
                url = o.optString("url", ""),
                snippet = o.optString("snippet", ""),
                imageUrl = o.optString("image_url", ""),
                fetchedAt = o.optString("fetched_at", "")
            )
        )
    }
    return SearchResult(
        productName = productName,
        needClarification = root.optBoolean("need_clarification", false),
        notes = stringList(root, "notes"),
        warnings = stringList(root, "warnings"),
        offers = offers,
        images = stringList(root, "images"),
        elapsedMs = root.optLong("elapsed_ms", 0L)
    )
}

private fun bitmapToJpeg(bmp: Bitmap): ByteArray {
    val out = ByteArrayOutputStream()
    bmp.compress(Bitmap.CompressFormat.JPEG, 90, out)
    return out.toByteArray()
}

private suspend fun searchRequest(query: String, imageBytes: ByteArray?): SearchResult =
    withContext(Dispatchers.IO) {
        val client = OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .readTimeout(120, TimeUnit.SECONDS)
            .writeTimeout(60, TimeUnit.SECONDS)
            .build()
        val bodyBuilder = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("query", query)
        if (imageBytes != null) {
            bodyBuilder.addFormDataPart(
                "image",
                "product.jpg",
                imageBytes.toRequestBody("image/jpeg".toMediaType())
            )
        }
        val request = Request.Builder()
            .url("${BuildConfig.BASE_URL}/api/search")
            .post(bodyBuilder.build())
            .build()
        client.newCall(request).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                throw IOException("HTTP ${response.code}: ${text.take(300)}")
            }
            parseResult(text)
        }
    }

@Composable
fun GheymatYabApp() {
    val context = LocalContext.current
    var query by remember { mutableStateOf("") }
    var imageBytes by remember { mutableStateOf<ByteArray?>(null) }
    var preview by remember { mutableStateOf<Bitmap?>(null) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var result by remember { mutableStateOf<SearchResult?>(null) }
    val scope = rememberCoroutineScope()

    val galleryLauncher = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
        if (uri != null) {
            try {
                val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                if (bytes != null && bytes.isNotEmpty()) {
                    imageBytes = bytes
                    preview = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                }
            } catch (e: Exception) {
                error = "خواندن تصویر ناموفق بود: ${e.message}"
            }
        }
    }

    val cameraLauncher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicturePreview()) { bmp: Bitmap? ->
        if (bmp != null) {
            preview = bmp
            imageBytes = bitmapToJpeg(bmp)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .verticalScroll(rememberScrollState())
            .padding(16.dp)
    ) {
        Text(
            text = "قیمت‌یاب",
            fontSize = 28.sp,
            fontWeight = FontWeight.Bold,
            color = MaterialTheme.colorScheme.primary
        )
        Text(
            text = "عکس محصول را بگیر یا نامش را بنویس؛ قیمت و لینک خرید را از همه‌جا پیدا کن",
            fontSize = 13.sp,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        Spacer(Modifier.height(14.dp))

        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("نام محصول (مثلاً گوشی سامسونگ A53)") },
            singleLine = true
        )
        Spacer(Modifier.height(10.dp))

        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(
                onClick = { cameraLauncher.launch(null) },
                modifier = Modifier.weight(1f)
            ) { Text("📷 عکس بگیر") }
            OutlinedButton(
                onClick = { galleryLauncher.launch("image/*") },
                modifier = Modifier.weight(1f)
            ) { Text("🖼 گالری") }
        }
        Spacer(Modifier.height(10.dp))

        preview?.let { bmp ->
            Box(modifier = Modifier.fillMaxWidth()) {
                Image(
                    bitmap = bmp.asImageBitmap(),
                    contentDescription = "پیش‌نمایش تصویر محصول",
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(180.dp)
                        .clip(RoundedCornerShape(14.dp)),
                    contentScale = ContentScale.Crop
                )
                TextButton(
                    onClick = {
                        imageBytes = null
                        preview = null
                    },
                    modifier = Modifier.align(Alignment.TopEnd)
                ) { Text("حذف عکس") }
            }
            Spacer(Modifier.height(10.dp))
        }

        Button(
            onClick = {
                if (!loading && (query.isNotBlank() || imageBytes != null)) {
                    loading = true
                    error = null
                    val q = query.trim()
                    val bytes = imageBytes
                    scope.launch {
                        try {
                            result = searchRequest(q, bytes)
                        } catch (e: Exception) {
                            error = e.message ?: "خطای ناشناخته"
                        } finally {
                            loading = false
                        }
                    }
                }
            },
            enabled = !loading && (query.isNotBlank() || imageBytes != null),
            modifier = Modifier
                .fillMaxWidth()
                .height(52.dp)
        ) {
            Text(if (loading) "در حال جستجو..." else "جستجو")
        }

        if (loading) {
            LinearProgressIndicator(modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
        }
        error?.let {
            Text(
                text = "خطا: $it",
                color = MaterialTheme.colorScheme.error,
                fontSize = 13.sp,
                modifier = Modifier.padding(top = 8.dp)
            )
        }

        result?.let { r -> ResultContent(r, context) }
    }
}

@Composable
private fun ResultContent(r: SearchResult, context: Context) {
    Spacer(Modifier.height(14.dp))
    r.productName?.let { name ->
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant)
        ) {
            Column(modifier = Modifier.padding(12.dp)) {
                Text("محصول شناسایی‌شده", fontSize = 11.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(name, fontWeight = FontWeight.Bold, fontSize = 16.sp)
            }
        }
        Spacer(Modifier.height(8.dp))
    }
    if (r.needClarification) {
        Card(
            modifier = Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(containerColor = Color(0xFF3B2F13))
        ) {
            Text(
                "تشخیص دقیق نبود؛ نام برند و مدل را بنویس یا عکس واضح‌تری بگیر و دوباره جستجو کن.",
                modifier = Modifier.padding(12.dp),
                fontSize = 13.sp
            )
        }
        Spacer(Modifier.height(8.dp))
    }
    r.notes.forEach { note ->
        Text(
            text = "یادداشت: $note",
            fontSize = 11.sp,
            color = Color(0xFF9CA3AF),
            modifier = Modifier.padding(vertical = 1.dp)
        )
    }
    r.warnings.forEach { warning ->
        Text(
            text = "هشدار: $warning",
            fontSize = 11.sp,
            color = Color(0xFFFBBF24),
            modifier = Modifier.padding(vertical = 1.dp)
        )
    }
    Text(
        text = "${r.offers.size} نتیجه • ${r.elapsedMs} میلی‌ثانیه",
        fontSize = 12.sp,
        color = Color(0xFF9CA3AF),
        modifier = Modifier.padding(top = 8.dp, bottom = 4.dp)
    )
    if (r.offers.isEmpty()) {
        Text("نتیجه‌ای پیدا نشد.", color = MaterialTheme.colorScheme.error)
    }
    r.offers.forEach { offer -> OfferCard(offer, context) }
}

@Composable
private fun OfferCard(offer: Offer, context: Context) {
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 5.dp)
            .clickable(enabled = offer.url.startsWith("http")) {
                try {
                    context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(offer.url)))
                } catch (_: Exception) {
                }
            }
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            if (offer.imageUrl.startsWith("http")) {
                AsyncImage(
                    model = offer.imageUrl,
                    contentDescription = offer.title,
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(150.dp)
                        .clip(RoundedCornerShape(10.dp)),
                    contentScale = ContentScale.Crop
                )
                Spacer(Modifier.height(8.dp))
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = offer.source,
                    fontSize = 11.sp,
                    color = MaterialTheme.colorScheme.secondary,
                    modifier = Modifier.weight(1f)
                )
                Text(
                    text = offer.price.ifBlank { "قیمت نامشخص" },
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    color = if (offer.price.isNotBlank()) MaterialTheme.colorScheme.primary else Color(0xFF9CA3AF)
                )
            }
            Spacer(Modifier.height(4.dp))
            Text(text = offer.title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            if (offer.snippet.isNotBlank()) {
                Spacer(Modifier.height(3.dp))
                Text(text = offer.snippet, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Spacer(Modifier.height(5.dp))
            Text(
                text = "آخرین بروزرسانی: ${offer.fetchedAt}  •  برای خرید لمس کنید ↗",
                fontSize = 10.sp,
                color = Color(0xFF9CA3AF)
            )
        }
    }
}
