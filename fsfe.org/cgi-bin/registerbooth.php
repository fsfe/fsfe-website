<?php

// Value the hidden field "formtime" has by default in the XHTML.
// The JavaScript replaces it with the seconds elapsed; if it arrives unchanged, JS did not run.
const FORMTIME_DEFAULT = '2001-10-25T12:34:00Z';
// Minimum seconds a person needs to fill in the form
const MIN_SECONDS = 4;

function send_email($name, $email, $experience, $material, $eventdescription, $city, $country, $startdate, $people, $address, $notes, $personalinfo)
{
    $url = 'https://helpdesk.fsfe.org/api/conversations';
    $apikey = getenv('FREESCOUT_API_KEY');
    $subject = 'Booth request from '.$name.' - '.$city;

    // Email to the person who filled the form
    $mailcustomer = '<html><body><p>Dear '.$name.',</p>';
    $mailcustomer .= '<p>thank you for your booth request for the event in '.$city.'. We will review your request and get back to you as soon as possible.</p>';
    $mailcustomer .= '<p>Best,<br/>The FSFE Team</p></body></html>';

    // Internal note with all the submitted details
    $mailbody = '<html><body><p>Hello,</p><p>'.$name.' has submitted a new booth request.</p>';
    $mailbody .= '<p>Please check the following details:<br/>';
    $mailbody .= 'Email: '.$email.'<br/>';
    $mailbody .= 'Organised a booth before: '.$experience.'<br/>';
    $mailbody .= 'Material requested: '.$material.'<br/>';
    $mailbody .= 'Event description: '.$eventdescription.'<br/>';
    $mailbody .= 'City: '.$city.'<br/>';
    $mailbody .= 'Country: '.$country.'<br/>';
    $mailbody .= 'Start date: '.$startdate.'<br/>';
    $mailbody .= 'Expected attendance: '.$people.'<br/>';
    $mailbody .= 'Shipping address: '.$address.'<br/>';
    $mailbody .= 'Additional notes: '.$notes.'<br/>';
    $mailbody .= 'Personal background: '.$personalinfo.'</p>';
    $jsondata = [
        'type' => 'email',
        'mailboxId' => 7,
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
        CURLOPT_USERAGENT => 'FSFE registerbooth.php',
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
    if ('nospam' != $_POST['email']) {
        exit('Thanks Dave.');
    }
    
    // time trap
    $formtime = $_POST['formtime'] ?? '';

    if (FORMTIME_DEFAULT === $formtime) {
        // The JS did not replace the value
        if (isset($_POST['human_check']) && is_string($_POST['human_check'])) {
            // Person without JS who saw the fallback question
            $answer = mb_strtolower(trim($_POST['human_check']));
            $valid  = ['europe']; // añade variantes
            if (!in_array($answer, $valid, true)) {
                exit('The answer to the verification question is incorrect. Please use the back button of the browser to return to the form.');
            }
        } else {
            // The question was not shown, so JS was expected but did not run
            exit('We could not verify your submission. Please reload the form with JavaScript enabled and try again.');
        }
    } elseif (is_string($formtime) && ctype_digit($formtime)) {
        // JS ran: it sent the seconds elapsed
        if ((int) $formtime < MIN_SECONDS) {
            exit('The form was submitted too quickly. Please wait a few seconds, use the back button of the browser and submit it again.');
        }
    } else {
        exit('The supplied data is incorrect. Please use the back button of the browser to return to the form.');
    }
    
    // sanity check all the needed fields are set
    if (
        empty($_POST['name'])
        || empty($_POST['email2'])
        || empty($_POST['experience'])
        || empty($_POST['material'])
        || empty($_POST['eventdescription'])
        || empty($_POST['city'])
        || empty($_POST['country'])
        || empty($_POST['startdate'])
        || empty($_POST['people'])
        || empty($_POST['address'])
    ) {
        exit('The supplied data is incorrect. Please use the back button of the browser to return to the form.');
    }
    // sanity check
    if (
        (
            'test' == strtolower($_POST['name'])
            || 'test' == strtolower($_POST['eventdescription'])
            || 'test' == strtolower($_POST['address'])
        ) && (
            !str_contains($_POST['email2'], 'fsfe.org')
        )
    ) {
        exit('Something seems to be wrong with the data you supplied.');
    }
    // all fine
    $lang = substr($_POST['language'], 0, 2);
    $email_response = send_email(
        htmlspecialchars($_POST['name']),
        htmlspecialchars($_POST['email2']),
        htmlspecialchars($_POST['experience']),
        htmlspecialchars($_POST['material']),
        htmlspecialchars($_POST['eventdescription']),
        htmlspecialchars($_POST['city']),
        htmlspecialchars($_POST['country']),
        htmlspecialchars($_POST['startdate']),
        htmlspecialchars($_POST['people']),
        htmlspecialchars($_POST['address']),
        htmlspecialchars($_POST['notes'] ?? ''),
        htmlspecialchars($_POST['personalinfo'] ?? '')
    );
    header('Location: https://test.fsfe.og/events/tools/boothregistration.html');
} else {
    exit('An error occured.');
}
