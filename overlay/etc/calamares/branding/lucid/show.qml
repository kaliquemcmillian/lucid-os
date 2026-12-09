import QtQuick 2.0;
import calamares.slideshow 1.0;

Presentation
{
    id: presentation
    Timer {
        interval: 12000
        running: true
        repeat: true
        onTriggered: presentation.goToNextSlide()
    }
    Slide { Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide1.png" } }
    Slide { Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide2.png" } }
    Slide { Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide3.png" } }
    Slide { Image { anchors.centerIn: parent; width: 810; height: 485; fillMode: Image.PreserveAspectFit; smooth: true; source: "slide4.png" } }
}
