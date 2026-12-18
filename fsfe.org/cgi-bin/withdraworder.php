<?php

function send_email($name, $address, $zip, $city, $country, $email, $orderid, $lang)
{
    $url = 'https://helpdesk.fsfe.org/api/conversations';
    $apikey = getenv('FREESCOUT_API_KEY');
    $subject = 'Withdraw from order '.$orderid;

    // Email to the person who filled the form
    $mailcustomer = '<html><body><p>Dear '.$name.',</p>';
    $mailcustomer .= '<p>we received your request to withdraw from the order '.$orderid.' we will process it as soon as possible.</p>';
    $mailcustomer .= '<p>Best,<br/>The Merchendise Team of the FSFE</p></body></html>';
    // Internal note with all the submitted details
    $mailbody = '<html><body><p>Hello,</p><p>'.$name.' is withdrawing the order '.$orderid.'.</p>';
    $mailbody .= '<p>Please check that the following details of the order match:<br/>';
    $mailbody .= 'Address: '.$address.'<br/>';
    $mailbody .= 'ZIP code: '.$zip.'<br/>';
    $mailbody .= 'City: '.$city.'<br/>';
    $mailbody .= 'Country: '.$country.'.</p>';
    $jsondata = [
        'type' => 'email',
        'mailboxId' => 7, // This is the Merchendise Inbox
        'subject' => $subject,
        'customer' => [
            'email' => $email,
            'firstName' => $name,
        ],
        'threads' => [
            [
                'text' => $mailcustomer,
                'type' => 'message',
                'user' => 6530,
            ],
            [
                'text' => $mailbody,
                'type' => 'note',
                'user' => 6584,
            ],
        ],
        'imported' => false,
        'assignTo' => 6584,
        'status' => 'active',
        'customFields' => [
            [
                'id' => 4,              // Order ID Custom Field
                'value' => $orderid ?? '',    // Donation ID
            ],
        ],
    ];
    $jsonDataEncoded = json_encode($jsondata);

    $curl = curl_init();
    curl_setopt_array($curl, [
        CURLOPT_RETURNTRANSFER => 1,
        CURLOPT_URL => $url,
        CURLOPT_POST => 1,
        CURLOPT_CUSTOMREQUEST => 'POST',
        CURLOPT_POSTFIELDS => $jsonDataEncoded,
        CURLOPT_HTTPHEADER => [
            'Content-Type: application/json',
            'Content-Length: '.strlen($jsonDataEncoded),
            'X-FreeScout-API-Key: '.$apikey,
        ],
        CURLOPT_USERAGENT => 'FSFE withdraworder.php',
    ]);
    $response = curl_exec($curl);
    curl_close($curl);

    return $response;
}

if ('POST' == $_SERVER['REQUEST_METHOD']) {
    // sanity check URL is not set
    if (!empty($_POST['url'])) {
        exit('The supplied data is incorrect. Please use the back button of the browser to return to the form.');
    }
    // sanity check all the needed fields are set
    if (empty($_POST['name']) || empty($_POST['address']) || empty($_POST['zip']) || empty($_POST['city']) || empty($_POST['country']) || empty($_POST['email']) || empty($_POST['orderid'])) {
        exit('All fields need to be filled. Please use the back button of the browser to return to the form.');
    }
    // sanity check the order ID has a valid format (2 letters + 10 digits)
    $orderid = is_string($_POST['orderid']) ? trim($_POST['orderid']) : '';
    if (!preg_match('/^[A-Za-z]{2}[0-9]{10}$/D', $orderid)) {
        exit('The order ID has an invalid format. Please use the back button of the browser to return to the form.');
    }
    // sanity check email
    $email = isset($_POST['email']) && is_string($_POST['email']) ? trim($_POST['email']) : '';
    // sanity check the email contain invalid characters
    if (preg_match('/[${}]/', $emailid)) {
        exit('The email address contains invalid characters. Please use the back button of the browser to return to the form.');
    }
    // sanity check the email format is valid
    if (!filter_var($email, FILTER_VALIDATE_EMAIL)) {
        exit('The email address is invalid. Please use the back button of the browser to return to the form.');
    }
    // sanity check the domain cannot be local
    $domain = strtolower(substr(strrchr($email, '@'), 1));
    if (
        false === strpos($domain, '.')
        || 'localhost' === $domain
        || '.localhost' === substr($domain, -10)
        || '.local' === substr($domain, -6)
    ) {
        exit('Please use an email address that can receive external mail. Please use the back button of the browser to return to the form.');
    }
    $lang = substr($_POST['language'], 0, 2);
    $email_response = send_email(
        htmlspecialchars($_POST['name']),
        htmlspecialchars($_POST['address']),
        htmlspecialchars($_POST['zip']),
        htmlspecialchars($_POST['city']),
        htmlspecialchars($_POST['country']),
        htmlspecialchars($email),
        htmlspecialchars($orderid),
        $lang
    );
    header("Location: https://fsfe.org/order/withdrawedfromorder.{$lang}.html");
} else {
    exit('An error occurred.');
}
