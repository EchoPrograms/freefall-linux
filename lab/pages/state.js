const save = s => { window.state = {...(window.state||{}), ...s}; navigator.sendBeacon('/state', JSON.stringify({page: location.pathname, ...window.state})); };
