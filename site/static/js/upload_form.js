/*
 * Upload image by image
 */

num_elements = 0;
total_elements = 0;
const forms = [];
const MAX_BATCH_IMAGES = 25;
const MAX_BATCH_BYTES = 25 * 1024 * 1024;   // Large requests can run into a timeout

function sendForms() {
    const statusDiv = document.getElementById("uploadStatus");
    let form = forms.pop();
    if (form) {
        const request = new XMLHttpRequest();

        request.addEventListener("load", (event) => {
            // A successful upload redirects back to this page
            const page = new DOMParser().parseFromString(request.responseText, "text/html");
            const errors = page.querySelector(".errorlist");
            if (request.status != 200 || errors) {
                const done = num_elements - forms.length - 1;
                statusDiv.textContent = "Upload stopped, " + done + " of " + num_elements
                    + " batches are stored. "
                    + (errors ? errors.textContent : "Error code: " + request.status);
                return;
            }
            statusDiv.innerHTML = "Upload status: " + Math.round((num_elements - forms.length)/num_elements*100) + "%";
            setTimeout(function() {sendForms();}, 5); // Give the browser time to render the UI
        });

        request.addEventListener("error", (event) => {
            statusDiv.innerHTML = "Upload Error";
        });

        request.open("POST", "", false);
        request.send(form);
    } else {
        statusDiv.innerHTML="Upload Done: " + total_elements + " images.";
    }
}

window.onload = function () {
    const form = document.getElementById("uploadForm");

    form.addEventListener("submit", (e) => {
        const statusDiv = document.getElementById("uploadStatus");

        statusDiv.style.display = '';
        form.style.display="none";

        const images = document.getElementById("id_image");

        total_elements = images.files.length;

        let split_counter = 0;
        let split_bytes = 0;

        let fd = new FormData(form);
        fd.delete("image");
        Array.from(images.files).forEach((file, i) => {
            if (split_counter > 0 && (split_counter >= MAX_BATCH_IMAGES
                    || split_bytes + file.size > MAX_BATCH_BYTES)) {
                split_counter = 0;
                split_bytes = 0;
                forms.push(fd);
                fd = new FormData(form);
                fd.delete("image");
            }
            split_counter++;
            split_bytes += file.size;
            fd.append("image", file);
        });
        forms.push(fd);

        form.reset();
        num_elements = forms.length;
        e.preventDefault();
        sendForms();
    });
}



